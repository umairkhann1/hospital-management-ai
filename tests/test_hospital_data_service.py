# Part of Hospital Management. See LICENSE file for full copyright and licensing details.
"""Read-only Stage 2B verification script for services/hospital_data_service.py.

Usage (runs strictly read-only against the `hospital_management` database):

    /home/umair/odoo-19.0/odoo-bin shell \
        -c /home/umair/odoo-19.0/debian/odoo.conf \
        -d hospital_management \
        --no-http \
        < /home/umair/odoo-19.0/custom_addons/hospital_management/tests/test_hospital_data_service.py

Optional environment variable (no password required):
    HOSPITAL_MANAGER_LOGIN=<login>

Safety guarantees:
- Aborts immediately unless `env.cr.dbname == 'hospital_management'`.
- Never uses `sudo()`, `SUPERUSER_ID`, raw SQL, or any create/write/unlink call.
- Switches to an active internal non-superuser Hospital Manager environment
  (`su=False`) before running any test.
- Reads actual database values dynamically; never assumes or invents data.
- Reports missing-data tests as SKIPPED instead of creating records.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
import json
import os
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import api
from odoo.exceptions import AccessError
from odoo.addons.hospital_management.services import hospital_data_service as hds


ALLOWED_DB_NAME = 'hospital_management'
MANAGER_GROUP_XMLID = 'hospital_management.group_hospital_manager'
SYSTEM_GROUP_XMLID = 'base.group_system'
SENSITIVE_PATIENT_FIELDS = frozenset({'phone', 'email', 'notes'})
SENSITIVE_DOCTOR_FIELDS = frozenset({'phone', 'email'})
SENSITIVE_APPT_FIELDS = frozenset({'notes'})


class _SkipTest(Exception):
    """Raised when a test cannot run because required DB data is absent."""


class _TestRunner:
    """Lightweight read-only test tracker."""

    def __init__(self) -> None:
        self.results: list[tuple[str, str, str]] = []

    def run(self, name: str, fn: Callable[[], str | None]) -> None:
        try:
            detail = fn() or 'ok'
            self.results.append(('PASS', name, detail))
        except _SkipTest as exc:
            self.results.append(('SKIP', name, str(exc)))
        except AssertionError as exc:
            self.results.append(('FAIL', name, str(exc) or 'Assertion failed'))
        except Exception as exc:  # noqa: BLE001
            self.results.append(('FAIL', name, f'{type(exc).__name__}: {exc}'))

    def summary(self) -> dict[str, int]:
        counts = {'PASS': 0, 'FAIL': 0, 'SKIP': 0}
        print('\n' + '=' * 78)
        print('STAGE 2B READ-ONLY TEST REPORT — hospital_data_service.py')
        print('=' * 78)
        for status, name, detail in self.results:
            counts[status] += 1
            print(f'[{status}] {name} — {detail}')
        print('-' * 78)
        print(
            f"Total: {len(self.results)} | "
            f"Passed: {counts['PASS']} | "
            f"Failed: {counts['FAIL']} | "
            f"Skipped: {counts['SKIP']}"
        )
        print('=' * 78)
        return counts


def _assert_target_database(env: Any) -> None:
    db_name = env.cr.dbname
    if db_name != ALLOWED_DB_NAME:
        raise RuntimeError(
            f'SAFETY ABORT: Connected database is {db_name!r}, expected '
            f'{ALLOWED_DB_NAME!r}.'
        )
    print(f'[OK] Verified target database: {db_name}')


def _get_manager_env(bootstrap_env: Any) -> Any:
    """Build an explicit non-superuser (`su=False`), non-admin Hospital Manager env.

    Strictly rejects users belonging to `base.group_system` both during
    automatic selection and when `HOSPITAL_MANAGER_LOGIN` is explicitly set.
    """
    manager_group = bootstrap_env.ref(MANAGER_GROUP_XMLID, raise_if_not_found=False)
    if not manager_group:
        raise RuntimeError(f'Group {MANAGER_GROUP_XMLID!r} not found.')

    requested_login = (os.environ.get('HOSPITAL_MANAGER_LOGIN') or '').strip()
    if requested_login:
        user = bootstrap_env['res.users'].search(
            [('login', '=', requested_login), ('active', '=', True)],
            limit=1,
        )
        if not user:
            raise RuntimeError(
                f'HOSPITAL_MANAGER_LOGIN={requested_login!r} not found or inactive.'
            )
    else:
        candidates = manager_group.all_user_ids.filtered(
            lambda u: (
                u.active
                and not u.share
                and u.login != '__system__'
                and u.id != 1
                and not u.has_group(SYSTEM_GROUP_XMLID)
            )
        )
        if not candidates:
            raise RuntimeError(
                'No active internal non-admin Hospital Manager user found '
                '(users in base.group_system are disallowed). Create or assign '
                'a dedicated Hospital Manager without system admin rights, or set '
                'HOSPITAL_MANAGER_LOGIN to that account.'
            )
        user = candidates.sorted('id')[0]

    if not user.active or user.share or user.login == '__system__' or user.id == 1:
        raise RuntimeError(f'SAFETY ABORT: Disallowed user {user.login!r}.')
    if user.has_group(SYSTEM_GROUP_XMLID):
        raise RuntimeError(
            f'SAFETY ABORT: User {user.login!r} belongs to {SYSTEM_GROUP_XMLID!r} '
            'and is disallowed for non-admin testing.'
        )
    if not user.has_group(MANAGER_GROUP_XMLID):
        raise RuntimeError(f'SAFETY ABORT: {user.login!r} is not a Hospital Manager.')

    user_ctx = {'lang': user.lang or 'en_US', 'tz': user.tz or 'UTC'}
    manager_env = api.Environment(bootstrap_env.cr, user.id, user_ctx, su=False)
    if manager_env.su:
        raise RuntimeError('SAFETY ABORT: Test environment unexpectedly has su=True.')

    print(
        f'[OK] Running read-only tests as non-superuser, non-admin '
        f'{manager_env.user.login!r} (uid={manager_env.uid}, su={manager_env.su}, '
        f'tz={user_ctx["tz"]})'
    )
    return manager_env


def _assert_json_serializable(value: Any, label: str) -> None:
    try:
        json.dumps(value)
    except (TypeError, ValueError) as exc:
        raise AssertionError(f'{label} is not JSON-serializable: {exc}') from exc


def _assert_raises_value_error(fn: Callable[[], Any], label: str) -> str:
    try:
        result = fn()
    except ValueError as exc:
        return f'raised ValueError ({exc})'
    raise AssertionError(f'{label} did not raise ValueError; returned {result!r}')


def _expected_tz_name(env: Any) -> str:
    ctx_tz = env.context.get('tz') if hasattr(env, 'context') and env.context else None
    raw_tz = ctx_tz if ctx_tz is not None and ctx_tz is not False else env.user.tz
    if not isinstance(raw_tz, str):
        return 'UTC'
    tz_name = raw_tz.strip()
    if not tz_name:
        return 'UTC'
    try:
        ZoneInfo(tz_name)
        return tz_name
    except (ZoneInfoNotFoundError, ValueError):
        return 'UTC'


def run_read_only_tests(bootstrap_env: Any) -> dict[str, int]:
    """Execute all read-only Stage 2B tests against `hospital_management`."""
    _assert_target_database(bootstrap_env)
    env = _get_manager_env(bootstrap_env)
    runner = _TestRunner()

    pat_model = env['hospital.patient']
    doc_model = env['hospital.doctor']
    dept_model = env['hospital.department']
    appt_model = env['hospital.appointment']

    sample_pat = pat_model.search([], limit=1)
    sample_doc = doc_model.search([], limit=1)
    sample_dept = dept_model.search([], limit=1)
    archived_dept = dept_model.with_context(active_test=False).search(
        [('active', '=', False)],
        limit=1,
    )
    sample_appt = appt_model.search([], limit=1)
    expected_tz = _expected_tz_name(env)

    # ------------------------------------------------------------------
    # PATIENTS
    # ------------------------------------------------------------------
    def test_patient_count() -> str:
        actual = hds.get_patient_count(env)
        expected = pat_model.search_count([])
        _assert_json_serializable(actual, 'get_patient_count')
        assert isinstance(actual, int) and actual == expected, f'{actual} != {expected}'
        return f'count={actual}'

    def test_search_patients_by_name() -> str:
        if not sample_pat:
            raise _SkipTest('No patient records exist in database.')
        token = sample_pat.name.split()[0]
        res = hds.search_patients(env, name=token, limit=50)
        _assert_json_serializable(res, 'search_patients(name)')
        assert any(r['patient_id'] == sample_pat.patient_id for r in res)
        for row in res:
            assert not (SENSITIVE_PATIENT_FIELDS & row.keys()), f'Leaked fields: {row.keys()}'
        return f'token={token!r}, matches={len(res)}'

    def test_search_patients_by_code() -> str:
        if not sample_pat:
            raise _SkipTest('No patient records exist in database.')
        res = hds.search_patients(env, patient_code=sample_pat.patient_id.lower())
        _assert_json_serializable(res, 'search_patients(patient_code)')
        assert len(res) == 1 and res[0]['patient_id'] == sample_pat.patient_id
        assert not (SENSITIVE_PATIENT_FIELDS & res[0].keys())
        return f'matched {sample_pat.patient_id}'

    def test_get_patient_details_valid() -> str:
        if not sample_pat:
            raise _SkipTest('No patient records exist in database.')
        res = hds.get_patient_details(env, sample_pat.patient_id)
        _assert_json_serializable(res, 'get_patient_details(valid)')
        assert res is not None
        assert res['patient_id'] == sample_pat.patient_id
        assert res['name'] == sample_pat.name
        assert res['priority'] == sample_pat.priority
        assert not (SENSITIVE_PATIENT_FIELDS & res.keys())
        return f'verified {sample_pat.patient_id}'

    def test_get_patient_details_invalid() -> str:
        res = hds.get_patient_details(env, 'PAT999999')
        _assert_json_serializable(res, 'get_patient_details(invalid)')
        assert res is None, f'Expected None, got {res!r}'
        return 'returned None'

    def test_search_patients_priority_and_age() -> str:
        if not sample_pat:
            raise _SkipTest('No patient records exist in database.')
        tested = []
        for prio in ('normal', 'medium', 'high'):
            expected_count = pat_model.search_count([('priority', '=', prio)])
            res = hds.search_patients(env, priority=prio, limit=50)
            _assert_json_serializable(res, f'search_patients(priority={prio})')
            assert all(r['priority'] == prio for r in res)
            assert len(res) == min(expected_count, 50)
            tested.append(f'{prio}:{len(res)}')

        age_pat = pat_model.search([('age', '>', 0)], limit=1)
        if age_pat:
            lo = max(0, age_pat.age - 5)
            hi = min(150, age_pat.age + 5)
            age_res = hds.search_patients(env, min_age=lo, max_age=hi, limit=50)
            _assert_json_serializable(age_res, 'search_patients(age)')
            assert all(lo <= r['age'] <= hi for r in age_res)
            assert any(r['patient_id'] == age_pat.patient_id for r in age_res)
            tested.append(f'age[{lo}..{hi}]:{len(age_res)}')
        return ', '.join(tested)

    # ------------------------------------------------------------------
    # DOCTORS
    # ------------------------------------------------------------------
    def test_doctor_count() -> str:
        actual = hds.get_doctor_count(env)
        expected = doc_model.search_count([])
        _assert_json_serializable(actual, 'get_doctor_count')
        assert isinstance(actual, int) and actual == expected, f'{actual} != {expected}'
        return f'count={actual}'

    def test_search_doctors_by_name() -> str:
        if not sample_doc:
            raise _SkipTest('No doctor records exist in database.')
        token = sample_doc.name.replace('Dr. ', '').split()[0]
        res = hds.search_doctors(env, name=token, limit=50)
        _assert_json_serializable(res, 'search_doctors(name)')
        assert any(r['doctor_id'] == sample_doc.doctor_id for r in res)
        for row in res:
            assert not (SENSITIVE_DOCTOR_FIELDS & row.keys())
        return f'token={token!r}, matches={len(res)}'

    def test_search_doctors_by_code() -> str:
        if not sample_doc:
            raise _SkipTest('No doctor records exist in database.')
        res = hds.search_doctors(env, doctor_code=sample_doc.doctor_id.lower())
        _assert_json_serializable(res, 'search_doctors(doctor_code)')
        assert len(res) == 1 and res[0]['doctor_id'] == sample_doc.doctor_id
        assert not (SENSITIVE_DOCTOR_FIELDS & res[0].keys())
        return f'matched {sample_doc.doctor_id}'

    def test_search_doctors_by_specialization() -> str:
        spec_doc = doc_model.search([('specialization', '!=', False)], limit=1)
        if not spec_doc:
            raise _SkipTest('No doctor record with specialization exists.')
        token = spec_doc.specialization.split()[0]
        res = hds.search_doctors(env, specialization=token, limit=50)
        _assert_json_serializable(res, 'search_doctors(specialization)')
        assert any(r['doctor_id'] == spec_doc.doctor_id for r in res)
        return f'token={token!r}, matches={len(res)}'

    def test_search_doctors_by_department() -> str:
        dept_doc = doc_model.search([('department_id', '!=', False)], limit=1)
        if not dept_doc:
            raise _SkipTest('No doctor linked to an active department exists.')
        dept_name = dept_doc.department_id.name
        expected = doc_model.search_count([('department_id.name', 'ilike', dept_name)])
        res = hds.search_doctors(env, department=dept_name, limit=50)
        _assert_json_serializable(res, 'search_doctors(department)')
        assert len(res) == min(expected, 50)
        assert all(dept_name.lower() in (r['department'] or '').lower() for r in res)
        return f'dept={dept_name!r}, matches={len(res)}'

    def test_get_doctor_details_valid() -> str:
        if not sample_doc:
            raise _SkipTest('No doctor records exist in database.')
        res = hds.get_doctor_details(env, sample_doc.doctor_id)
        _assert_json_serializable(res, 'get_doctor_details(valid)')
        assert res is not None
        assert res['doctor_id'] == sample_doc.doctor_id
        assert res['name'] == sample_doc.name
        assert res['department'] == (sample_doc.department_id.name if sample_doc.department_id else None)
        assert not (SENSITIVE_DOCTOR_FIELDS & res.keys())
        return f'verified {sample_doc.doctor_id}'

    # ------------------------------------------------------------------
    # DEPARTMENTS
    # ------------------------------------------------------------------
    def test_department_count() -> str:
        actual = hds.get_department_count(env)
        expected = dept_model.search_count([])
        _assert_json_serializable(actual, 'get_department_count')
        assert isinstance(actual, int) and actual == expected, f'{actual} != {expected}'
        return f'active_count={actual}'

    def test_search_departments_by_name() -> str:
        if not sample_dept:
            raise _SkipTest('No active department records exist in database.')
        res = hds.search_departments(env, name=sample_dept.name[:4], limit=50)
        _assert_json_serializable(res, 'search_departments(name)')
        assert any(r['name'] == sample_dept.name for r in res)
        assert all(r['active'] is True for r in res)
        return f'matches={len(res)}'

    def test_get_department_details() -> str:
        if not sample_dept:
            raise _SkipTest('No active department records exist in database.')
        res = hds.get_department_details(env, sample_dept.name.lower())
        _assert_json_serializable(res, 'get_department_details')
        assert res is not None
        assert res['name'] == sample_dept.name
        assert res['active'] is True
        expected_ids = set(sample_dept.doctor_ids.mapped('doctor_id'))
        actual_ids = {d['doctor_id'] for d in res['doctors']}
        assert actual_ids == expected_ids, f'{actual_ids} != {expected_ids}'
        return f'{res["name"]}: {res["doctor_count"]} doctor(s)'

    def test_archived_department_handling() -> str:
        if not archived_dept:
            raise _SkipTest('No archived department exists in database.')
        active_only = hds.search_departments(env, name=archived_dept.name, include_archived=False, limit=50)
        with_archived = hds.search_departments(env, name=archived_dept.name, include_archived=True, limit=50)
        _assert_json_serializable(active_only, 'search_departments(include_archived=False)')
        _assert_json_serializable(with_archived, 'search_departments(include_archived=True)')
        assert all(r['name'] != archived_dept.name for r in active_only)
        assert any(r['name'] == archived_dept.name and r['active'] is False for r in with_archived)
        return f'archived {archived_dept.name!r} excluded by default and included when requested'

    # ------------------------------------------------------------------
    # APPOINTMENTS
    # ------------------------------------------------------------------
    def test_appointment_count() -> str:
        actual = hds.get_appointment_count(env)
        expected = appt_model.search_count([])
        _assert_json_serializable(actual, 'get_appointment_count')
        assert isinstance(actual, int) and actual == expected, f'{actual} != {expected}'
        return f'count={actual}'

    def test_search_appointments_by_state() -> str:
        if not sample_appt:
            raise _SkipTest('No appointment records exist in database.')
        parts = []
        for state in ('scheduled', 'completed', 'cancelled'):
            expected = appt_model.search_count([('state', '=', state)])
            res = hds.search_appointments(env, state=state, limit=50)
            _assert_json_serializable(res, f'search_appointments(state={state})')
            assert all(r['state'] == state for r in res)
            assert len(res) == min(expected, 50)
            for row in res:
                assert not (SENSITIVE_APPT_FIELDS & row.keys())
            parts.append(f'{state}:{len(res)}')
        return ', '.join(parts)

    def test_search_appointments_by_patient_code() -> str:
        if not sample_appt:
            raise _SkipTest('No appointment records exist in database.')
        p_code = sample_appt.patient_id.patient_id
        expected = appt_model.search_count([('patient_id.patient_id', '=', p_code)])
        res = hds.search_appointments(env, patient_code=p_code, limit=50)
        _assert_json_serializable(res, 'search_appointments(patient_code)')
        assert len(res) == min(expected, 50)
        assert all(r['patient_id'] == p_code for r in res)
        return f'patient={p_code}, matches={len(res)}'

    def test_search_appointments_by_doctor_code() -> str:
        if not sample_appt:
            raise _SkipTest('No appointment records exist in database.')
        d_code = sample_appt.doctor_id.doctor_id
        expected = appt_model.search_count([('doctor_id.doctor_id', '=', d_code)])
        res = hds.search_appointments(env, doctor_code=d_code, limit=50)
        _assert_json_serializable(res, 'search_appointments(doctor_code)')
        assert len(res) == min(expected, 50)
        assert all(r['doctor_id'] == d_code for r in res)
        return f'doctor={d_code}, matches={len(res)}'

    def test_search_appointments_by_department() -> str:
        dept_appt = appt_model.search([('doctor_id.department_id', '!=', False)], limit=1)
        if not dept_appt:
            raise _SkipTest('No appointment linked to a doctor with an active department exists.')
        dept_name = dept_appt.doctor_id.department_id.name
        expected = appt_model.search_count([('doctor_id.department_id.name', 'ilike', dept_name)])
        res = hds.search_appointments(env, department=dept_name, limit=50)
        _assert_json_serializable(res, 'search_appointments(department)')
        assert len(res) == min(expected, 50)
        assert all((r['department'] or '').lower() == dept_name.lower() for r in res)
        return f'dept={dept_name!r}, matches={len(res)}'

    def test_search_appointments_date_range_and_timezone() -> str:
        if not sample_appt:
            raise _SkipTest('No appointment records exist in database.')
        user_tz = ZoneInfo(expected_tz)
        raw_dt = sample_appt.appointment_date
        utc_dt = raw_dt.astimezone(UTC) if raw_dt.tzinfo else raw_dt.replace(tzinfo=UTC)
        local_dt = utc_dt.astimezone(user_tz)
        day_str = local_dt.date().isoformat()
        res = hds.search_appointments(env, date_from=day_str, date_to=day_str, limit=50)
        _assert_json_serializable(res, 'search_appointments(date_range)')
        assert len(res) >= 1, f'Expected sample appointment on {day_str}'
        for row in res:
            assert row['timezone'] == expected_tz, f"{row['timezone']} != {expected_tz}"
            parsed = datetime.fromisoformat(row['appointment_date'])
            assert parsed.tzinfo is not None, 'Returned appointment_date lacks timezone offset'
            assert parsed.date().isoformat() == day_str, f'{parsed.date()} != {day_str}'
        return f'date={day_str}, tz={expected_tz}, matches={len(res)}'

    def test_validated_timezone_conversion() -> str:
        if not sample_appt:
            raise _SkipTest('No appointment records exist in database.')
        user_tz = ZoneInfo(expected_tz)
        raw_dt = sample_appt.appointment_date
        utc_dt = raw_dt.astimezone(UTC) if raw_dt.tzinfo else raw_dt.replace(tzinfo=UTC)
        expected_iso = utc_dt.astimezone(user_tz).isoformat()
        day_str = utc_dt.astimezone(user_tz).date().isoformat()
        res = hds.search_appointments(
            env,
            patient_code=sample_appt.patient_id.patient_id,
            doctor_code=sample_appt.doctor_id.doctor_id,
            date_from=day_str,
            date_to=day_str,
            limit=50,
        )
        _assert_json_serializable(res, 'search_appointments(validated_tz)')
        assert any(
            row['appointment_date'] == expected_iso and row['timezone'] == expected_tz
            for row in res
        ), f'Expected {expected_iso} ({expected_tz}) in {res!r}'
        return f'verified exact conversion {expected_iso} ({expected_tz})'

    def test_invalid_timezone_fallback() -> str:
        bad_tz_env = api.Environment(
            env.cr,
            env.uid,
            {'lang': env.context.get('lang') or 'en_US', 'tz': 'Invalid/Timezone'},
            su=False,
        )
        assert not bad_tz_env.su
        stats = hds.get_appointment_statistics(bad_tz_env)
        _assert_json_serializable(stats, 'get_appointment_statistics(invalid_tz)')
        assert stats['timezone'] == 'UTC', f"Expected UTC, got {stats['timezone']!r}"
        if not sample_appt:
            raise _SkipTest('No appointment exists to verify datetime UTC fallback.')
        res = hds.search_appointments(
            bad_tz_env,
            patient_code=sample_appt.patient_id.patient_id,
            doctor_code=sample_appt.doctor_id.doctor_id,
            limit=50,
        )
        _assert_json_serializable(res, 'search_appointments(invalid_tz)')
        assert res and all(row['timezone'] == 'UTC' for row in res)
        parsed = datetime.fromisoformat(res[0]['appointment_date'])
        assert parsed.utcoffset() == timedelta(0), f'Expected +00:00 offset, got {parsed}'
        return 'invalid tz fell back cleanly to UTC'

    def test_non_string_timezone_fallback() -> str:
        non_str_tz_env = api.Environment(
            env.cr,
            env.uid,
            {'lang': env.context.get('lang') or 'en_US', 'tz': 12345},
            su=False,
        )
        assert not non_str_tz_env.su
        stats = hds.get_appointment_statistics(non_str_tz_env)
        _assert_json_serializable(stats, 'get_appointment_statistics(non_string_tz)')
        assert stats['timezone'] == 'UTC', f"Expected UTC, got {stats['timezone']!r}"
        if not sample_appt:
            raise _SkipTest('No appointment exists to verify datetime UTC fallback.')
        res = hds.search_appointments(
            non_str_tz_env,
            patient_code=sample_appt.patient_id.patient_id,
            doctor_code=sample_appt.doctor_id.doctor_id,
            limit=50,
        )
        _assert_json_serializable(res, 'search_appointments(non_string_tz)')
        assert res and all(row['timezone'] == 'UTC' for row in res)
        parsed = datetime.fromisoformat(res[0]['appointment_date'])
        assert parsed.utcoffset() == timedelta(0), f'Expected +00:00 offset, got {parsed}'
        return 'non-string tz fell back cleanly to UTC'

    def test_date_to_exclusive_boundary_logic() -> str:
        user_tz = ZoneInfo(expected_tz)
        upper = hds._parse_date_boundary('2026-12-26', 'date_to', user_tz, end_of_day=True)
        assert upper is not None
        upper_utc, _upper_str, operator = upper
        assert operator == '<', f"Expected exclusive '<', got {operator!r}"

        expected_next_day_utc = (
            datetime.combine(datetime(2026, 12, 27).date(), time(0, 0, 0), tzinfo=user_tz)
            .astimezone(UTC)
            .replace(tzinfo=None)
        )
        assert upper_utc == expected_next_day_utc

        frac_local_utc = (
            datetime(2026, 12, 26, 23, 59, 59, 500000, tzinfo=user_tz)
            .astimezone(UTC)
            .replace(tzinfo=None)
        )
        assert frac_local_utc < upper_utc, 'Fractional-second instant should be included'
        assert not (expected_next_day_utc < upper_utc), 'Next day 00:00:00 must be excluded'

        explicit_dt = hds._parse_date_boundary(
            '2026-12-26 23:59:59', 'date_to', user_tz, end_of_day=True
        )
        assert explicit_dt is not None and explicit_dt[2] == '<='
        return f"date-only uses '< {upper_utc.isoformat()}Z'; explicit datetime keeps '<='"

    def test_date_to_fractional_second_live_record() -> str:
        frac_appt = None
        last_id = 0

        while True:
            batch = appt_model.search(
                [('id', '>', last_id)],
                order='id',
                limit=200,
            )

            if not batch:
                break

            frac_appt = next(
                (
                    record for record in batch
                    if record.appointment_date
                    and record.appointment_date.microsecond > 0
                ),
                None,
            )

            if frac_appt:
                break

            last_id = batch[-1].id

        if not frac_appt:
            raise _SkipTest(
                'No appointment with fractional seconds exists in database.'
            )

        user_tz = ZoneInfo(expected_tz)

        utc_dt = (
            frac_appt.appointment_date.astimezone(UTC)
            if frac_appt.appointment_date.tzinfo
            else frac_appt.appointment_date.replace(tzinfo=UTC)
        )

        day_str = utc_dt.astimezone(user_tz).date().isoformat()
        expected_iso = utc_dt.astimezone(user_tz).isoformat()

        res = hds.search_appointments(
            env,
            patient_code=frac_appt.patient_id.patient_id,
            doctor_code=frac_appt.doctor_id.doctor_id,
            date_from=day_str,
            date_to=day_str,
            limit=50,
        )

        _assert_json_serializable(
            res, 'search_appointments(fractional_second)'
        )

        assert any(
            row['appointment_date'] == expected_iso
            for row in res
        )

        return f'matched fractional-second appointment {expected_iso}'
    def test_service_rejects_superuser_environment() -> str:
        super_env = api.Environment(
            env.cr,
            env.uid,
            dict(env.context),
            su=True,
        )

        try:
            hds.get_patient_count(super_env)
        except AccessError:
            return 'superuser environment correctly rejected'

        raise AssertionError(
            'Hospital data service accepted a superuser environment.'
        )
    def test_manager_selection_rejects_system_admin() -> str:
        sys_admins = bootstrap_env['res.users'].search(
            [('active', '=', True), ('share', '=', False), ('login', '!=', '__system__')],
        ).filtered(lambda u: u.id != 1 and u.has_group(SYSTEM_GROUP_XMLID))
        if not sys_admins:
            raise _SkipTest('No active internal base.group_system user exists to test rejection.')
        target_admin = sys_admins.sorted('id')[0]
        had_env_var = 'HOSPITAL_MANAGER_LOGIN' in os.environ
        original_login = os.environ.get('HOSPITAL_MANAGER_LOGIN')
        try:
            os.environ['HOSPITAL_MANAGER_LOGIN'] = target_admin.login
            try:
                _get_manager_env(bootstrap_env)
            except RuntimeError as exc:
                return f'rejected {target_admin.login!r} ({exc})'
            raise AssertionError(
                f'_get_manager_env accepted base.group_system user {target_admin.login!r}'
            )
        finally:
            if had_env_var and original_login is not None:
                os.environ['HOSPITAL_MANAGER_LOGIN'] = original_login
            else:
                os.environ.pop('HOSPITAL_MANAGER_LOGIN', None)



    # ------------------------------------------------------------------
    # STATISTICS
    # ------------------------------------------------------------------
    def test_appointment_statistics() -> str:
        stats = hds.get_appointment_statistics(env)
        _assert_json_serializable(stats, 'get_appointment_statistics')
        expected_total = appt_model.search_count([])
        assert stats['total_appointments'] == expected_total
        assert stats['total_appointments'] == hds.get_appointment_count(env)

        state_sum = 0
        for state in ('scheduled', 'completed', 'cancelled'):
            expected_state = appt_model.search_count([('state', '=', state)])
            assert stats['by_state'][state] == expected_state, (
                f"{state}: {stats['by_state'][state]} != {expected_state}"
            )
            state_sum += stats['by_state'][state]
        assert state_sum == stats['total_appointments'], f'{state_sum} != {stats["total_appointments"]}'

        if not stats['departments_truncated']:
            dept_sum = sum(item['count'] for item in stats['by_department'])
            assert dept_sum == stats['total_appointments'], f'{dept_sum} != {stats["total_appointments"]}'
        return f"total={stats['total_appointments']}, by_state={stats['by_state']}"

    # ------------------------------------------------------------------
    # EDGE CASES & SAFETY
    # ------------------------------------------------------------------
    def test_empty_search_parameters() -> str:
        p = hds.search_patients(env, name='   ', patient_code=None, priority='', limit=5)
        d = hds.search_doctors(env, name='', specialization='  ', department=None, limit=5)
        dept = hds.search_departments(env, name='  ', limit=5)
        a = hds.search_appointments(env, state='', patient_code='  ', date_from='', date_to=None, limit=5)
        for label, payload in (('p', p), ('d', d), ('dept', dept), ('a', a)):
            _assert_json_serializable(payload, f'empty_params:{label}')
            assert len(payload) <= 5
        return 'all empty/whitespace params handled safely'

    def test_invalid_state_and_priority() -> str:
        m1 = _assert_raises_value_error(
            lambda: hds.search_appointments(env, state='pending'),
            'invalid appointment state',
        )
        m2 = _assert_raises_value_error(
            lambda: hds.search_patients(env, priority='critical'),
            'invalid patient priority',
        )
        return f'{m1}; {m2}'

    def test_invalid_dates_and_range() -> str:
        _assert_raises_value_error(
            lambda: hds.search_appointments(env, date_from='not-a-date'),
            'invalid date_from',
        )
        _assert_raises_value_error(
            lambda: hds.search_appointments(env, date_to='2026-13-45'),
            'invalid calendar date_to',
        )
        later = (datetime.now().date() + timedelta(days=10)).isoformat()
        earlier = datetime.now().date().isoformat()
        _assert_raises_value_error(
            lambda: hds.search_appointments(env, date_from=later, date_to=earlier),
            'date_from > date_to',
        )
        _assert_raises_value_error(
            lambda: hds.search_appointments(env, date_from='2026-12-27', date_to='2026-12-26'),
            'adjacent inverted date-only range',
        )
        return 'invalid formats and inverted date ranges rejected'

    def test_limits_and_age_validation() -> str:
        _assert_raises_value_error(lambda: hds.search_patients(env, limit=-1), 'negative limit')
        _assert_raises_value_error(lambda: hds.search_patients(env, limit=0), 'zero limit')
        _assert_raises_value_error(lambda: hds.search_patients(env, limit=True), 'bool limit')
        _assert_raises_value_error(lambda: hds.search_patients(env, min_age=40, max_age=20), 'min_age > max_age')
        _assert_raises_value_error(lambda: hds.search_patients(env, min_age=-1), 'negative age')
        _assert_raises_value_error(lambda: hds.search_patients(env, max_age=200), 'age > 150')

        capped = hds.search_patients(env, limit=100)
        _assert_json_serializable(capped, 'limit=100')
        assert len(capped) <= 50, f'Expected <= 50, got {len(capped)}'
        return f'invalid limits/ages rejected; limit=100 returned {len(capped)} (<= 50)'

    def test_empty_search_results() -> str:
        sentinel = '__NONEXISTENT_HMS_TEST_TOKEN_987654__'
        assert hds.search_patients(env, name=sentinel) == []
        assert hds.search_doctors(env, name=sentinel) == []
        assert hds.search_departments(env, name=sentinel) == []
        assert hds.get_department_details(env, sentinel) is None
        assert hds.get_doctor_details(env, 'DOC999999') is None
        assert hds.search_appointments(env, patient_code='PAT999999') == []
        return 'all empty queries returned [] or None'

    # Register & run all tests
    runner.run('Patients: get_patient_count', test_patient_count)
    runner.run('Patients: search by name', test_search_patients_by_name)
    runner.run('Patients: search by code', test_search_patients_by_code)
    runner.run('Patients: get details (valid)', test_get_patient_details_valid)
    runner.run('Patients: get details (invalid)', test_get_patient_details_invalid)
    runner.run('Patients: priority & age filters', test_search_patients_priority_and_age)

    runner.run('Doctors: get_doctor_count', test_doctor_count)
    runner.run('Doctors: search by name', test_search_doctors_by_name)
    runner.run('Doctors: search by code', test_search_doctors_by_code)
    runner.run('Doctors: search by specialization', test_search_doctors_by_specialization)
    runner.run('Doctors: search by department', test_search_doctors_by_department)
    runner.run('Doctors: get details (valid)', test_get_doctor_details_valid)

    runner.run('Departments: get_department_count', test_department_count)
    runner.run('Departments: search by name', test_search_departments_by_name)
    runner.run('Departments: get details', test_get_department_details)
    runner.run('Departments: archived handling', test_archived_department_handling)

    runner.run('Appointments: get_appointment_count', test_appointment_count)
    runner.run('Appointments: search by state', test_search_appointments_by_state)
    runner.run('Appointments: search by patient_code', test_search_appointments_by_patient_code)
    runner.run('Appointments: search by doctor_code', test_search_appointments_by_doctor_code)
    runner.run('Appointments: search by department', test_search_appointments_by_department)
    runner.run('Appointments: date range & timezone', test_search_appointments_date_range_and_timezone)
    runner.run('Timezone: validated conversion', test_validated_timezone_conversion)
    runner.run('Timezone: invalid tz fallback to UTC', test_invalid_timezone_fallback)
    runner.run('Timezone: non-string tz fallback to UTC', test_non_string_timezone_fallback)
    runner.run('Date boundary: exclusive date_to logic', test_date_to_exclusive_boundary_logic)
    runner.run('Date boundary: live fractional-second record', test_date_to_fractional_second_live_record)

    runner.run('Statistics: appointment statistics', test_appointment_statistics)

    runner.run('Edge/Safety: empty search params', test_empty_search_parameters)
    runner.run('Edge/Safety: invalid state & priority', test_invalid_state_and_priority)
    runner.run('Edge/Safety: invalid dates & inverted range', test_invalid_dates_and_range)
    runner.run('Edge/Safety: limits & age validation', test_limits_and_age_validation)
    runner.run('Edge/Safety: empty search results', test_empty_search_results)
    runner.run('Security: reject system admin manager', test_manager_selection_rejects_system_admin)
    runner.run(
    'Security: reject superuser environment',
    test_service_rejects_superuser_environment,
)

    return runner.summary()


if 'env' not in globals():
    raise SystemExit(
        'This read-only test script must be executed via Odoo shell:\n'
        '  /home/umair/odoo-19.0/odoo-bin shell '
        '-c /home/umair/odoo-19.0/debian/odoo.conf '
        '-d hospital_management --no-http '
        '< /home/umair/odoo-19.0/custom_addons/hospital_management/tests/test_hospital_data_service.py'
    )

try:
    run_read_only_tests(env)
finally:
    # Guaranteed read-only: discard transaction state on exit.
    env.cr.rollback()
