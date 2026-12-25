# Part of Hospital Management. See LICENSE file for full copyright and licensing details.
"""Read-only LangGraph tool wrappers for `services/hospital_data_service.py`.

Every tool delegates exclusively to an existing function in
`hospital_data_service.py` using the requesting user's Odoo environment (`env`).
No tool can create, update, or delete records, use `sudo()`, reference
`SUPERUSER_ID`, execute raw SQL, or accept arbitrary model names/domains.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Literal

from langchain_core.tools import StructuredTool
from odoo.exceptions import AccessError
from pydantic import BaseModel, Field

from . import hospital_data_service as hds


HOSPITAL_USER_GROUP = 'hospital_management.group_hospital_user'


class _EmptyArgs(BaseModel):
    """Schema for parameterless count/statistics tools."""


class _SearchPatientsArgs(BaseModel):
    name: str | None = Field(default=None, description='Partial patient name to match.')
    patient_code: str | None = Field(default=None, description='Exact patient code (e.g. PAT0001).')
    priority: Literal['normal', 'medium', 'high'] | None = Field(
        default=None,
        description='Patient priority level.',
    )
    min_age: int | None = Field(default=None, ge=0, le=150, description='Minimum patient age (0-150).')
    max_age: int | None = Field(default=None, ge=0, le=150, description='Maximum patient age (0-150).')
    limit: int = Field(default=20, ge=1, le=50, description='Maximum records to return (1-50).')


class _PatientCodeArgs(BaseModel):
    patient_code: str = Field(..., min_length=1, description='Exact patient ID code (e.g. PAT0001).')


class _SearchDoctorsArgs(BaseModel):
    name: str | None = Field(default=None, description='Partial doctor name to match.')
    doctor_code: str | None = Field(default=None, description='Exact doctor code (e.g. DOC0001).')
    specialization: str | None = Field(default=None, description='Partial specialization to match.')
    department: str | None = Field(default=None, description='Partial department name to match.')
    limit: int = Field(default=20, ge=1, le=50, description='Maximum records to return (1-50).')


class _DoctorCodeArgs(BaseModel):
    doctor_code: str = Field(..., min_length=1, description='Exact doctor ID code (e.g. DOC0001).')


class _SearchDepartmentsArgs(BaseModel):
    name: str | None = Field(default=None, description='Partial department name to match.')
    include_archived: bool = Field(default=False, description='Include archived departments if true.')
    limit: int = Field(default=20, ge=1, le=50, description='Maximum records to return (1-50).')


class _DepartmentNameArgs(BaseModel):
    department_name: str = Field(..., min_length=1, description='Department name (e.g. Cardiology).')


class _SearchAppointmentsArgs(BaseModel):
    state: Literal['scheduled', 'completed', 'cancelled'] | None = Field(
        default=None,
        description='Appointment status.',
    )
    patient_code: str | None = Field(default=None, description='Exact patient code (e.g. PAT0001).')
    doctor_code: str | None = Field(default=None, description='Exact doctor code (e.g. DOC0001).')
    department: str | None = Field(default=None, description='Partial department name (via doctor).')
    date_from: str | None = Field(
        default=None,
        description='Start date/datetime in ISO format (YYYY-MM-DD or YYYY-MM-DD HH:MM:SS).',
    )
    date_to: str | None = Field(
        default=None,
        description='End date/datetime in ISO format (YYYY-MM-DD or YYYY-MM-DD HH:MM:SS).',
    )
    limit: int = Field(default=20, ge=1, le=50, description='Maximum records to return (1-50).')


def assert_safe_user_env(env: Any) -> None:
    """Reject missing, superuser, portal/public, or non-hospital environments."""
    if env is None or not hasattr(env, 'user') or not hasattr(env, 'su'):
        raise PermissionError('A valid authenticated Odoo user environment is required.')
    if env.su:
        raise PermissionError('Superuser environments are not permitted for the AI assistant.')
    user = env.user
    if not user or not getattr(user, 'active', False) or getattr(user, 'share', False):
        raise PermissionError('An active internal Odoo user is required.')
    if not user.has_group(HOSPITAL_USER_GROUP):
        raise PermissionError(
            'You do not have permission to use the Hospital AI Assistant.'
        )


def _run_safely(env: Any, fn: Callable[[], Any]) -> str:
    """Execute a read-only service call and return a JSON-serialized envelope."""
    try:
        assert_safe_user_env(env)
        data = fn()
        return json.dumps({'ok': True, 'data': data}, ensure_ascii=False)
    except PermissionError as exc:
        return json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False)
    except AccessError:
        return json.dumps(
            {'ok': False, 'error': 'Access denied to the requested hospital data.'},
            ensure_ascii=False,
        )
    except ValueError as exc:
        return json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return json.dumps(
            {'ok': False, 'error': 'Unable to retrieve hospital data at this time.'},
            ensure_ascii=False,
        )


def build_hospital_tools(env: Any) -> list[StructuredTool]:
    """Create the 12 read-only LangGraph tools bound to the caller's `env`."""
    assert_safe_user_env(env)

    return [
        # --- Patient tools ---
        StructuredTool.from_function(
            name='get_patient_count',
            description='Return the exact total number of registered patients.',
            func=lambda: _run_safely(env, lambda: hds.get_patient_count(env)),
            args_schema=_EmptyArgs,
        ),
        StructuredTool.from_function(
            name='search_patients',
            description=(
                'Search patients by partial name, exact patient code (PAT####), '
                'priority (normal/medium/high), or age range. Excludes phone, email, and notes.'
            ),
            func=lambda name=None, patient_code=None, priority=None, min_age=None, max_age=None, limit=20: _run_safely(
                env,
                lambda: hds.search_patients(
                    env,
                    name=name,
                    patient_code=patient_code,
                    priority=priority,
                    min_age=min_age,
                    max_age=max_age,
                    limit=limit,
                ),
            ),
            args_schema=_SearchPatientsArgs,
        ),
        StructuredTool.from_function(
            name='get_patient_details',
            description='Get non-sensitive details for a single patient using exact PAT ID code.',
            func=lambda patient_code: _run_safely(
                env,
                lambda: hds.get_patient_details(env, patient_code),
            ),
            args_schema=_PatientCodeArgs,
        ),
        # --- Doctor tools ---
        StructuredTool.from_function(
            name='get_doctor_count',
            description='Return the exact total number of doctors.',
            func=lambda: _run_safely(env, lambda: hds.get_doctor_count(env)),
            args_schema=_EmptyArgs,
        ),
        StructuredTool.from_function(
            name='search_doctors',
            description=(
                'Search doctors by partial name, exact doctor code (DOC####), '
                'specialization, or department name. Excludes phone and email.'
            ),
            func=lambda name=None, doctor_code=None, specialization=None, department=None, limit=20: _run_safely(
                env,
                lambda: hds.search_doctors(
                    env,
                    name=name,
                    doctor_code=doctor_code,
                    specialization=specialization,
                    department=department,
                    limit=limit,
                ),
            ),
            args_schema=_SearchDoctorsArgs,
        ),
        StructuredTool.from_function(
            name='get_doctor_details',
            description='Get non-sensitive details for a single doctor using exact DOC ID code.',
            func=lambda doctor_code: _run_safely(
                env,
                lambda: hds.get_doctor_details(env, doctor_code),
            ),
            args_schema=_DoctorCodeArgs,
        ),
        # --- Department tools ---
        StructuredTool.from_function(
            name='get_department_count',
            description='Return the exact total number of active hospital departments.',
            func=lambda: _run_safely(env, lambda: hds.get_department_count(env)),
            args_schema=_EmptyArgs,
        ),
        StructuredTool.from_function(
            name='search_departments',
            description=(
                'Search hospital departments by partial name and return linked doctors '
                '(ID and name). Archived departments are excluded by default.'
            ),
            func=lambda name=None, include_archived=False, limit=20: _run_safely(
                env,
                lambda: hds.search_departments(
                    env,
                    name=name,
                    include_archived=include_archived,
                    limit=limit,
                ),
            ),
            args_schema=_SearchDepartmentsArgs,
        ),
        StructuredTool.from_function(
            name='get_department_details',
            description='Get details and linked doctors for an active department by name.',
            func=lambda department_name: _run_safely(
                env,
                lambda: hds.get_department_details(env, department_name),
            ),
            args_schema=_DepartmentNameArgs,
        ),
        # --- Appointment tools ---
        StructuredTool.from_function(
            name='get_appointment_count',
            description='Return the exact total number of appointments.',
            func=lambda: _run_safely(env, lambda: hds.get_appointment_count(env)),
            args_schema=_EmptyArgs,
        ),
        StructuredTool.from_function(
            name='search_appointments',
            description=(
                'Search appointments by state (scheduled/completed/cancelled), '
                'patient code, doctor code, department name, or ISO date range. '
                'Timestamps are returned in the user timezone. Excludes notes.'
            ),
            func=lambda state=None, patient_code=None, doctor_code=None, department=None, date_from=None, date_to=None, limit=20: _run_safely(
                env,
                lambda: hds.search_appointments(
                    env,
                    state=state,
                    patient_code=patient_code,
                    doctor_code=doctor_code,
                    department=department,
                    date_from=date_from,
                    date_to=date_to,
                    limit=limit,
                ),
            ),
            args_schema=_SearchAppointmentsArgs,
        ),
        StructuredTool.from_function(
            name='get_appointment_statistics',
            description=(
                'Return exact appointment statistics computed via Odoo ORM, '
                'including total count and counts grouped by state, department, and doctor.'
            ),
            func=lambda: _run_safely(env, lambda: hds.get_appointment_statistics(env)),
            args_schema=_EmptyArgs,
        ),
    ]
