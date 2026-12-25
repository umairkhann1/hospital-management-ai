# Part of Hospital Management. See LICENSE file for full copyright and licensing details.
"""Read-only Odoo 19 ORM data retrieval service for Hospital Management.

Security guarantees:
- Always uses the caller-supplied Odoo environment (`env`).
- Never calls `sudo()`, never references `SUPERUSER_ID`, and never runs raw SQL.
- Enforces Odoo 19 unified access checks (`model.check_access('read')`), which
  validate both ACLs (`ir.model.access`) and record rules (`ir.rule`).
- Only queries an allowlist of fixed Hospital Management models and explicit
  safe fields (excludes patient phone, email, and notes, and doctor phone and
  email by default).
- Never accepts arbitrary model names, domains, or field selections.
- Caps all list results to MAX_LIMIT (50) records.
- Returns plain JSON-serializable Python values only (never Odoo recordsets).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import fields
from odoo.exceptions import AccessError

DEFAULT_LIMIT = 20
MAX_LIMIT = 50

_ALLOWED_MODELS = frozenset({
    'hospital.patient',
    'hospital.doctor',
    'hospital.department',
    'hospital.appointment',
})

_ALLOWED_PRIORITIES = ('normal', 'medium', 'high')
_ALLOWED_APPOINTMENT_STATES = ('scheduled', 'completed', 'cancelled')

_PATIENT_FIELDS = (
    'patient_id',
    'name',
    'age',
    'gender',
    'registration_date',
    'priority',
)

_DOCTOR_FIELDS = (
    'doctor_id',
    'name',
    'specialization',
    'department_id',
)

_DEPARTMENT_FIELDS = (
    'name',
    'active',
    'doctor_ids',
)

_APPOINTMENT_FIELDS = (
    'patient_id',
    'doctor_id',
    'appointment_date',
    'state',
)


# ---------------------------------------------------------------------------
# Internal validation, security, and formatting helpers
# ---------------------------------------------------------------------------

def _get_authorized_model(env: Any, model_name: str) -> Any:
    """Return an allowlisted Odoo model after verifying read access.

    Uses Odoo 19's unified `check_access('read')`, enforcing ACLs and record
    rules strictly under the caller's environment without privilege escalation.
    """
    if env is None or not hasattr(env, '__getitem__'):
        raise ValueError('A valid Odoo environment (env) is required.')

    if getattr(env, 'su', False):
        raise AccessError(
            'Hospital data service does not allow superuser environments.'
        )
    if model_name not in _ALLOWED_MODELS:
        raise ValueError(f'Model {model_name!r} is not allowed by this service.')

    model = env[model_name]
    model.check_access('read')
    return model


def _normalize_limit(limit: int | None) -> int:
    """Validate and clamp result limit to the safe range [1, MAX_LIMIT]."""
    if limit is None:
        return DEFAULT_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError('limit must be an integer.')
    if limit < 1:
        raise ValueError('limit must be at least 1.')
    return min(limit, MAX_LIMIT)


def _clean_text(value: str | None, field_name: str) -> str | None:
    """Validate an optional string filter and strip surrounding whitespace."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f'{field_name} must be a string.')
    cleaned = value.strip()
    return cleaned or None


def _escape_ilike(value: str) -> str:
    """Escape SQL LIKE wildcard characters for safe substring/exact ilike filters."""
    return value.replace('\\', '\\\\').replace('%', r'\%').replace('_', r'\_')


def _clean_code(value: str | None, field_name: str, required: bool = False) -> str | None:
    """Validate and normalize sequence codes such as PAT0001 or DOC0001."""
    cleaned = _clean_text(value, field_name)
    if cleaned is None:
        if required:
            raise ValueError(f'{field_name} is required and cannot be empty.')
        return None
    return cleaned.upper()


def _validate_choice(
    value: str | None,
    allowed: tuple[str, ...],
    field_name: str,
) -> str | None:
    """Validate an optional selection filter against its model allowlist."""
    cleaned = _clean_text(value, field_name)
    if cleaned is None:
        return None
    normalized = cleaned.lower()
    if normalized not in allowed:
        raise ValueError(
            f"Invalid {field_name} {value!r}. Allowed values: {', '.join(allowed)}."
        )
    return normalized


def _validate_age(value: int | None, field_name: str) -> int | None:
    """Validate an optional age filter matching hospital.patient constraints (0..150)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f'{field_name} must be an integer.')
    if value < 0 or value > 150:
        raise ValueError(f'{field_name} must be between 0 and 150.')
    return value


def _get_user_timezone(env: Any) -> tuple[str, ZoneInfo]:
    """Resolve and validate the current user's IANA timezone, falling back to UTC.

    If `env.context['tz']` is explicitly provided (not None/False), validate
    that exact value directly; non-string, empty, or invalid names fall back
    immediately to UTC. Otherwise validate `env.user.tz` the same way.
    """
    ctx_tz = env.context.get('tz') if hasattr(env, 'context') and env.context else None
    if ctx_tz is not None and ctx_tz is not False:
        raw_tz = ctx_tz
    else:
        raw_tz = env.user.tz

    if not isinstance(raw_tz, str):
        return 'UTC', ZoneInfo('UTC')

    tz_name = raw_tz.strip()
    if not tz_name:
        return 'UTC', ZoneInfo('UTC')

    try:
        return tz_name, ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return 'UTC', ZoneInfo('UTC')


def _parse_date_boundary(
    value: str | date | datetime | None,
    field_name: str,
    user_tz: ZoneInfo,
    end_of_day: bool = False,
) -> tuple[datetime, str, str] | None:
    """Parse a date/datetime filter in the user's timezone into UTC ORM parts.

    Returns `(utc_naive, utc_string, operator)` where:
    - `date_from` (`end_of_day=False`) uses inclusive `'>='`.
    - Date-only `date_to` (`end_of_day=True`) uses the start of the next local
      calendar day with exclusive `'<'` so fractional seconds are included.
    - Explicit datetime `date_to` (`end_of_day=True`) preserves inclusive `'<='`.
    """
    if value is None:
        return None

    operator = '<=' if end_of_day else '>='

    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=user_tz)
    elif isinstance(value, date):
        if end_of_day:
            target_date = value + timedelta(days=1)
            operator = '<'
        else:
            target_date = value
        dt = datetime.combine(target_date, time(0, 0, 0), tzinfo=user_tz)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            if 'T' in raw or ' ' in raw:
                parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))
                dt = parsed if parsed.tzinfo else parsed.replace(tzinfo=user_tz)
            else:
                parsed_date = date.fromisoformat(raw)
                if end_of_day:
                    target_date = parsed_date + timedelta(days=1)
                    operator = '<'
                else:
                    target_date = parsed_date
                dt = datetime.combine(target_date, time(0, 0, 0), tzinfo=user_tz)
        except ValueError as exc:
            raise ValueError(
                f'Invalid {field_name} {value!r}. Expected ISO date (YYYY-MM-DD) '
                'or datetime (YYYY-MM-DD HH:MM:SS).'
            ) from exc
    else:
        raise ValueError(
            f'{field_name} must be an ISO date/datetime string, date, or datetime.'
        )

    utc_naive = dt.astimezone(UTC).replace(tzinfo=None)
    return utc_naive, fields.Datetime.to_string(utc_naive), operator


def _serialize_patient(record: Any) -> dict[str, Any]:
    """Serialize allowed non-sensitive fields from a hospital.patient record."""
    return {
        'patient_id': record.patient_id or None,
        'name': record.name,
        'age': record.age if record.age is not False else None,
        'gender': record.gender or None,
        'registration_date': (
            fields.Date.to_string(record.registration_date)
            if record.registration_date
            else None
        ),
        'priority': record.priority,
    }


def _serialize_doctor(record: Any) -> dict[str, Any]:
    """Serialize allowed non-sensitive fields from a hospital.doctor record."""
    return {
        'doctor_id': record.doctor_id or None,
        'name': record.name,
        'specialization': record.specialization or None,
        'department': record.department_id.name if record.department_id else None,
    }


def _serialize_department(record: Any) -> dict[str, Any]:
    """Serialize a hospital.department record with its linked doctors."""
    doctors = [
        {
            'doctor_id': doc.doctor_id or None,
            'name': doc.name,
        }
        for doc in record.doctor_ids
    ]
    return {
        'name': record.name,
        'active': bool(record.active),
        'doctor_count': len(doctors),
        'doctors': doctors,
    }


def _serialize_appointment(record: Any, tz_name: str, user_tz: ZoneInfo) -> dict[str, Any]:
    """Serialize allowed fields from a hospital.appointment record in validated user tz."""
    if record.appointment_date:
        raw_dt = record.appointment_date
        utc_dt = raw_dt.astimezone(UTC) if raw_dt.tzinfo else raw_dt.replace(tzinfo=UTC)
        local_dt = utc_dt.astimezone(user_tz)
    else:
        local_dt = None
    return {
        'patient_id': record.patient_id.patient_id or None,
        'patient_name': record.patient_id.name,
        'doctor_id': record.doctor_id.doctor_id or None,
        'doctor_name': record.doctor_id.name,
        'department': (
            record.doctor_id.department_id.name
            if record.doctor_id.department_id
            else None
        ),
        'appointment_date': local_dt.isoformat() if local_dt else None,
        'timezone': tz_name,
        'state': record.state,
    }


# ---------------------------------------------------------------------------
# Patient retrieval functions
# ---------------------------------------------------------------------------

def get_patient_count(env: Any) -> int:
    """Return the total number of patient records readable by the current user."""
    patient_model = _get_authorized_model(env, 'hospital.patient')
    return int(patient_model.search_count([]))


def search_patients(
    env: Any,
    name: str | None = None,
    patient_code: str | None = None,
    priority: str | None = None,
    min_age: int | None = None,
    max_age: int | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Search patients using safe allowlisted filters.

    Excludes phone, email, and clinical notes by default.
    """
    patient_model = _get_authorized_model(env, 'hospital.patient')
    safe_limit = _normalize_limit(limit)

    clean_name = _clean_text(name, 'name')
    clean_code = _clean_code(patient_code, 'patient_code')
    clean_priority = _validate_choice(priority, _ALLOWED_PRIORITIES, 'priority')
    clean_min_age = _validate_age(min_age, 'min_age')
    clean_max_age = _validate_age(max_age, 'max_age')

    if clean_min_age is not None and clean_max_age is not None and clean_min_age > clean_max_age:
        raise ValueError('min_age cannot be greater than max_age.')

    domain: list[tuple[str, str, Any]] = []
    if clean_name:
        domain.append(('name', 'ilike', _escape_ilike(clean_name)))
    if clean_code:
        domain.append(('patient_id', '=', clean_code))
    if clean_priority:
        domain.append(('priority', '=', clean_priority))
    if clean_min_age is not None:
        domain.append(('age', '>=', clean_min_age))
    if clean_max_age is not None:
        domain.append(('age', '<=', clean_max_age))

    records = patient_model.search(domain, limit=safe_limit)
    records.fetch(list(_PATIENT_FIELDS))
    return [_serialize_patient(rec) for rec in records]


def get_patient_details(env: Any, patient_code: str) -> dict[str, Any] | None:
    """Return non-sensitive details for a single patient by PAT ID, or None."""
    patient_model = _get_authorized_model(env, 'hospital.patient')
    clean_code = _clean_code(patient_code, 'patient_code', required=True)

    record = patient_model.search([('patient_id', '=', clean_code)], limit=1)
    if not record:
        return None
    record.fetch(list(_PATIENT_FIELDS))
    return _serialize_patient(record)


# ---------------------------------------------------------------------------
# Doctor retrieval functions
# ---------------------------------------------------------------------------

def get_doctor_count(env: Any) -> int:
    """Return the total number of doctor records readable by the current user."""
    doctor_model = _get_authorized_model(env, 'hospital.doctor')
    return int(doctor_model.search_count([]))


def search_doctors(
    env: Any,
    name: str | None = None,
    doctor_code: str | None = None,
    specialization: str | None = None,
    department: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Search doctors using safe allowlisted filters.

    Excludes phone and email by default.
    """
    doctor_model = _get_authorized_model(env, 'hospital.doctor')
    _get_authorized_model(env, 'hospital.department')
    safe_limit = _normalize_limit(limit)

    clean_name = _clean_text(name, 'name')
    clean_code = _clean_code(doctor_code, 'doctor_code')
    clean_spec = _clean_text(specialization, 'specialization')
    clean_dept = _clean_text(department, 'department')

    domain: list[tuple[str, str, Any]] = []
    if clean_name:
        domain.append(('name', 'ilike', _escape_ilike(clean_name)))
    if clean_code:
        domain.append(('doctor_id', '=', clean_code))
    if clean_spec:
        domain.append(('specialization', 'ilike', _escape_ilike(clean_spec)))
    if clean_dept:
        domain.append(('department_id.name', 'ilike', _escape_ilike(clean_dept)))

    records = doctor_model.search(domain, limit=safe_limit)
    records.fetch(list(_DOCTOR_FIELDS))
    return [_serialize_doctor(rec) for rec in records]


def get_doctor_details(env: Any, doctor_code: str) -> dict[str, Any] | None:
    """Return non-sensitive details for a single doctor by DOC ID, or None."""
    doctor_model = _get_authorized_model(env, 'hospital.doctor')
    _get_authorized_model(env, 'hospital.department')
    clean_code = _clean_code(doctor_code, 'doctor_code', required=True)

    record = doctor_model.search([('doctor_id', '=', clean_code)], limit=1)
    if not record:
        return None
    record.fetch(list(_DOCTOR_FIELDS))
    return _serialize_doctor(record)


# ---------------------------------------------------------------------------
# Department retrieval functions
# ---------------------------------------------------------------------------

def get_department_count(env: Any) -> int:
    """Return the number of active department records readable by the user."""
    department_model = _get_authorized_model(env, 'hospital.department')
    return int(department_model.search_count([]))


def search_departments(
    env: Any,
    name: str | None = None,
    include_archived: bool = False,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Search departments and include their associated doctor names and IDs.

    Archived departments (`active=False`) are excluded unless
    `include_archived=True`.
    """
    if not isinstance(include_archived, bool):
        raise ValueError('include_archived must be a boolean.')

    department_model = _get_authorized_model(env, 'hospital.department')
    _get_authorized_model(env, 'hospital.doctor')
    safe_limit = _normalize_limit(limit)

    clean_name = _clean_text(name, 'name')
    domain: list[tuple[str, str, Any]] = []
    if clean_name:
        domain.append(('name', 'ilike', _escape_ilike(clean_name)))

    search_model = (
        department_model.with_context(active_test=False)
        if include_archived
        else department_model
    )
    records = search_model.search(domain, limit=safe_limit)
    records.fetch(list(_DEPARTMENT_FIELDS))
    return [_serialize_department(rec) for rec in records]


def get_department_details(env: Any, department_name: str) -> dict[str, Any] | None:
    """Return an active department's details and associated doctors, or None."""
    department_model = _get_authorized_model(env, 'hospital.department')
    _get_authorized_model(env, 'hospital.doctor')

    clean_name = _clean_text(department_name, 'department_name')
    if clean_name is None:
        raise ValueError('department_name is required and cannot be empty.')

    record = department_model.search(
        [('name', '=ilike', _escape_ilike(clean_name))],
        limit=1,
    )
    if not record:
        return None
    record.fetch(list(_DEPARTMENT_FIELDS))
    return _serialize_department(record)


# ---------------------------------------------------------------------------
# Appointment retrieval functions
# ---------------------------------------------------------------------------

def get_appointment_count(env: Any) -> int:
    """Return the total number of appointment records readable by the user."""
    appointment_model = _get_authorized_model(env, 'hospital.appointment')
    return int(appointment_model.search_count([]))


def search_appointments(
    env: Any,
    state: str | None = None,
    patient_code: str | None = None,
    doctor_code: str | None = None,
    department: str | None = None,
    date_from: str | date | datetime | None = None,
    date_to: str | date | datetime | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Search appointments using safe filters and user-timezone timestamps.

    Excludes appointment notes by default.
    """
    appointment_model = _get_authorized_model(env, 'hospital.appointment')
    _get_authorized_model(env, 'hospital.patient')
    _get_authorized_model(env, 'hospital.doctor')
    _get_authorized_model(env, 'hospital.department')
    safe_limit = _normalize_limit(limit)

    clean_state = _validate_choice(state, _ALLOWED_APPOINTMENT_STATES, 'state')
    clean_patient_code = _clean_code(patient_code, 'patient_code')
    clean_doctor_code = _clean_code(doctor_code, 'doctor_code')
    clean_department = _clean_text(department, 'department')

    tz_name, user_tz = _get_user_timezone(env)
    parsed_from = _parse_date_boundary(date_from, 'date_from', user_tz, end_of_day=False)
    parsed_to = _parse_date_boundary(date_to, 'date_to', user_tz, end_of_day=True)

    if parsed_from and parsed_to:
        if parsed_to[2] == '<' and parsed_from[0] >= parsed_to[0]:
            raise ValueError('date_from cannot be later than date_to.')
        if parsed_to[2] == '<=' and parsed_from[0] > parsed_to[0]:
            raise ValueError('date_from cannot be later than date_to.')

    domain: list[tuple[str, str, Any]] = []
    if clean_state:
        domain.append(('state', '=', clean_state))
    if clean_patient_code:
        domain.append(('patient_id.patient_id', '=', clean_patient_code))
    if clean_doctor_code:
        domain.append(('doctor_id.doctor_id', '=', clean_doctor_code))
    if clean_department:
        domain.append(('doctor_id.department_id.name', 'ilike', _escape_ilike(clean_department)))
    if parsed_from:
        domain.append(('appointment_date', parsed_from[2], parsed_from[1]))
    if parsed_to:
        domain.append(('appointment_date', parsed_to[2], parsed_to[1]))

    records = appointment_model.search(domain, limit=safe_limit)
    records.fetch(list(_APPOINTMENT_FIELDS))
    return [_serialize_appointment(rec, tz_name, user_tz) for rec in records]


def get_appointment_statistics(env: Any) -> dict[str, Any]:
    """Compute appointment counts grouped by state, doctor, and department via ORM.

    Uses Odoo 19's `_read_group()` directly so counts are exact and computed
    deterministically by PostgreSQL/ORM rather than by an LLM.
    """
    appointment_model = _get_authorized_model(env, 'hospital.appointment')
    _get_authorized_model(env, 'hospital.doctor')
    _get_authorized_model(env, 'hospital.department')

    total = int(appointment_model.search_count([]))

    by_state = {state_key: 0 for state_key in _ALLOWED_APPOINTMENT_STATES}
    state_groups = appointment_model._read_group(
        domain=[],
        groupby=['state'],
        aggregates=['__count'],
    )
    for state_value, count in state_groups:
        if state_value in by_state:
            by_state[state_value] = int(count)

    doctor_groups = appointment_model._read_group(
        domain=[],
        groupby=['doctor_id'],
        aggregates=['__count'],
        order='__count DESC',
    )

    by_doctor: list[dict[str, Any]] = []
    dept_totals: dict[str, int] = {}

    for doctor_rec, count in doctor_groups:
        int_count = int(count)
        dept_name = (
            doctor_rec.department_id.name
            if doctor_rec and doctor_rec.department_id
            else 'Unassigned'
        )
        dept_totals[dept_name] = dept_totals.get(dept_name, 0) + int_count

        if len(by_doctor) < MAX_LIMIT:
            by_doctor.append({
                'doctor_id': doctor_rec.doctor_id if doctor_rec else None,
                'doctor_name': doctor_rec.name if doctor_rec else None,
                'department': dept_name,
                'count': int_count,
            })

    by_department = [
        {'department': dept_name, 'count': dept_count}
        for dept_name, dept_count in sorted(
            dept_totals.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    tz_name, _ = _get_user_timezone(env)
    return {
        'total_appointments': total,
        'by_state': by_state,
        'by_department': by_department[:MAX_LIMIT],
        'by_doctor': by_doctor,
        'doctors_truncated': len(doctor_groups) > MAX_LIMIT,
        'departments_truncated': len(dept_totals) > MAX_LIMIT,
        'timezone': tz_name,
    }
