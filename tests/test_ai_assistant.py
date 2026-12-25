# Part of Hospital Management. See LICENSE file for full copyright and licensing details.
"""Automated mocked unit tests for the Hospital AI Assistant integration.

Tests run completely offline without PostgreSQL writes or Gemini API usage.
If optional runtime packages (`langgraph`, `langchain_core`, `pydantic`,
`dotenv`) or `odoo` are not installed in the current interpreter, lightweight
stubs are installed purely in-memory so the tests remain runnable anywhere.

Run:
    python3 -m unittest tests/test_ai_assistant.py -v
"""

from __future__ import annotations

import ast
from datetime import UTC, date, datetime
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest


MODULE_ROOT = Path(__file__).resolve().parent.parent


def _install_stubs_if_missing() -> None:
    """Provide minimal in-memory stubs only for packages absent in this interpreter."""
    if 'odoo' not in sys.modules:
        odoo_mod = types.ModuleType('odoo')
        fields_mod = types.ModuleType('odoo.fields')
        exc_mod = types.ModuleType('odoo.exceptions')

        class _Date:
            @staticmethod
            def to_string(d):
                return d.strftime('%Y-%m-%d')

        class _Datetime:
            @staticmethod
            def to_string(dt):
                return dt.strftime('%Y-%m-%d %H:%M:%S')

        class AccessError(Exception):
            pass

        fields_mod.Date = _Date
        fields_mod.Datetime = _Datetime
        exc_mod.AccessError = AccessError
        odoo_mod.fields = fields_mod
        odoo_mod.exceptions = exc_mod

        sys.modules['odoo'] = odoo_mod
        sys.modules['odoo.fields'] = fields_mod
        sys.modules['odoo.exceptions'] = exc_mod

    if 'dotenv' not in sys.modules:
        dotenv_mod = types.ModuleType('dotenv')

        def load_dotenv(dotenv_path=None, override=False):
            if dotenv_path and Path(dotenv_path).is_file():
                for line in Path(dotenv_path).read_text(encoding='utf-8').splitlines():
                    line = line.strip()
                    if not line or line.startswith('#') or '=' not in line:
                        continue
                    k, v = line.split('=', 1)
                    k, v = k.strip(), v.strip().strip('"').strip("'")
                    if override or k not in os.environ:
                        os.environ[k] = v
            return True

        dotenv_mod.load_dotenv = load_dotenv
        sys.modules['dotenv'] = dotenv_mod

    if 'pydantic' not in sys.modules:
        pyd_mod = types.ModuleType('pydantic')

        class BaseModel:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

        def Field(default=None, **_kwargs):
            return default

        pyd_mod.BaseModel = BaseModel
        pyd_mod.Field = Field
        sys.modules['pydantic'] = pyd_mod

    if 'langchain_core.tools' not in sys.modules:
        lc_mod = sys.modules.setdefault('langchain_core', types.ModuleType('langchain_core'))
        tools_mod = types.ModuleType('langchain_core.tools')

        class StructuredTool:
            def __init__(self, name, description, func, args_schema):
                self.name = name
                self.description = description
                self.func = func
                self.args_schema = args_schema

            @classmethod
            def from_function(cls, name, description, func, args_schema):
                return cls(name=name, description=description, func=func, args_schema=args_schema)

            def invoke(self, args=None):
                return self.func(**(args or {}))

        tools_mod.StructuredTool = StructuredTool
        lc_mod.tools = tools_mod
        sys.modules['langchain_core.tools'] = tools_mod

    if 'langgraph.prebuilt' not in sys.modules:
        lg_mod = sys.modules.setdefault('langgraph', types.ModuleType('langgraph'))
        prebuilt_mod = types.ModuleType('langgraph.prebuilt')

        class _MockAIMessage:
            def __init__(self, content):
                self.content = content

        class _MockAgent:
            def __init__(self, llm, tools, prompt=None):
                self.llm = llm
                self.tools = {t.name: t for t in tools}
                self.prompt = prompt

            def invoke(self, inputs, config=None):
                return self.llm.handle(inputs, self.tools, config=config)

        def create_react_agent(llm, tools, prompt=None, **_kwargs):
            return _MockAgent(llm, tools, prompt=prompt)

        prebuilt_mod.create_react_agent = create_react_agent
        prebuilt_mod._MockAIMessage = _MockAIMessage
        lg_mod.prebuilt = prebuilt_mod
        sys.modules['langgraph.prebuilt'] = prebuilt_mod


_install_stubs_if_missing()

# Register lightweight package entry so services import without loading Odoo models.
if 'hospital_management' not in sys.modules:
    _hm_pkg = types.ModuleType('hospital_management')
    _hm_pkg.__path__ = [str(MODULE_ROOT)]
    sys.modules['hospital_management'] = _hm_pkg

ai_config = importlib.import_module('hospital_management.services.ai_config')
ai_tools = importlib.import_module('hospital_management.services.ai_tools')
ai_agent = importlib.import_module('hospital_management.services.ai_agent')


class _FakeUser:
    def __init__(self, active=True, share=False, hospital_user=True, tz='Asia/Karachi'):
        self.active = active
        self.share = share
        self.tz = tz
        self._hospital_user = hospital_user

    def has_group(self, xmlid):
        if xmlid == ai_tools.HOSPITAL_USER_GROUP:
            return self._hospital_user
        return False


class _FakeObj:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class _FakeRecSet(list):
    def fetch(self, _fields):
        pass

    def __getattr__(self, name):
        if len(self) == 1:
            return getattr(self[0], name)
        raise AttributeError(name)


def _match(rec, domain):
    for field, op, val in domain:
        obj = rec
        for part in field.split('.'):
            obj = getattr(obj, part, None) if obj else None
        if op == '=' and obj != val:
            return False
        if op == '>=' and not (obj is not None and obj >= val):
            return False
        if op == '<=' and not (obj is not None and obj <= val):
            return False
        if op == 'ilike':
            unesc = val.replace(r'\%', '%').replace(r'\_', '_').replace('\\\\', '\\')
            if not obj or unesc.lower() not in str(obj).lower():
                return False
        if op == '=ilike':
            unesc = val.replace(r'\%', '%').replace(r'\_', '_').replace('\\\\', '\\')
            if not obj or unesc.lower() != str(obj).lower():
                return False
    return True


class _FakeModel:
    def __init__(self, rows, active_filter=True):
        self._rows = rows
        self._active_filter = active_filter

    def check_access(self, op):
        assert op == 'read'

    def with_context(self, **kw):
        return _FakeModel(self._rows, active_filter=kw.get('active_test', True))

    def _visible(self):
        if self._active_filter and self._rows and hasattr(self._rows[0], 'active'):
            return [r for r in self._rows if r.active]
        return list(self._rows)

    def search_count(self, domain):
        return sum(1 for r in self._visible() if _match(r, domain))

    def search(self, domain, limit=None):
        matched = [r for r in self._visible() if _match(r, domain)]
        return _FakeRecSet(matched[:limit] if limit is not None else matched)

    def _read_group(self, domain, groupby=(), aggregates=(), order=None):
        rows = [r for r in self._visible() if _match(r, domain)]
        counts = {}
        for r in rows:
            key = getattr(r, groupby[0])
            counts[key] = counts.get(key, 0) + 1
        return list(counts.items())


class _FakeEnv(dict):
    def __init__(self, user=None, su=False, context=None):
        super().__init__()
        self.user = user or _FakeUser()
        self.su = su
        self.context = context or {'tz': self.user.tz}
        self.uid = 7 if not su else 1


def _build_fake_env(su=False, hospital_user=True) -> _FakeEnv:
    env = _FakeEnv(user=_FakeUser(hospital_user=hospital_user), su=su)
    dept = _FakeObj(name='Cardiology', active=True, doctor_ids=_FakeRecSet())
    doc = _FakeObj(
        doctor_id='DOC0001',
        name='Dr. Aaron Patel',
        specialization='Interventional Cardiology',
        department_id=dept,
        phone='+1-555-010-0101',
        email='doc@example.com',
    )
    dept.doctor_ids.append(doc)
    pat = _FakeObj(
        patient_id='PAT0002',
        name='Beatrice Alvarez',
        age=58,
        gender='female',
        registration_date=date(2026, 10, 1),
        priority='high',
        phone='+1-555-011-0002',
        email='pat@example.com',
        notes='PRIVATE NOTE',
    )
    appt = _FakeObj(
        patient_id=pat,
        doctor_id=doc,
        appointment_date=datetime(2026, 12, 26, 9, 0, 0),
        state='scheduled',
        notes='PRIVATE APPT NOTE',
    )
    env['hospital.department'] = _FakeModel([dept])
    env['hospital.doctor'] = _FakeModel([doc])
    env['hospital.patient'] = _FakeModel([pat])
    env['hospital.appointment'] = _FakeModel([appt])
    return env


class _RoutingMockLLM:
    """Mock LLM that routes questions to the expected LangGraph tool."""

    def __init__(self, fail_exc: Exception | None = None):
        self.fail_exc = fail_exc
        self.called_tools: list[str] = []

    def handle(self, inputs, tools, config=None):
        if self.fail_exc is not None:
            raise self.fail_exc

        q = inputs['messages'][-1]['content'].lower()
        if 'how many patients' in q:
            tool_name, args = 'get_patient_count', {}
        elif 'pat0002' in q or 'find patient' in q:
            tool_name, args = 'get_patient_details', {'patient_code': 'PAT0002'}
        elif 'specialize' in q or 'interventional' in q:
            tool_name, args = 'search_doctors', {'specialization': 'Interventional'}
        elif 'department' in q and 'appointment' not in q:
            tool_name, args = 'get_department_details', {'department_name': 'Cardiology'}
        elif 'appointment' in q:
            tool_name, args = 'search_appointments', {'state': 'scheduled'}
        else:
            tool_name, args = 'get_appointment_statistics', {}

        self.called_tools.append(tool_name)
        raw_out = tools[tool_name].invoke(args)
        payload = json.loads(raw_out)
        content = f"TOOL={tool_name} RESULT={json.dumps(payload['data'])}" if payload['ok'] else payload['error']
        return {'messages': [_FakeObj(content=content)]}


class TestAIAssistantIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.env = _build_fake_env()
        self._orig_key = os.environ.get('GEMINI_API_KEY')
        self._orig_model = os.environ.get('GEMINI_MODEL')

    def tearDown(self) -> None:
        if self._orig_key is None:
            os.environ.pop('GEMINI_API_KEY', None)
        else:
            os.environ['GEMINI_API_KEY'] = self._orig_key
        if self._orig_model is None:
            os.environ.pop('GEMINI_MODEL', None)
        else:
            os.environ['GEMINI_MODEL'] = self._orig_model

    def test_01_config_loads_and_masks_key(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / '.env'
            env_file.write_text('GEMINI_API_KEY=test-secret-key-123\nGEMINI_MODEL=gemini-3.5-flash-lite\n', encoding='utf-8')
            os.environ.pop('GEMINI_API_KEY', None)
            os.environ.pop('GEMINI_MODEL', None)
            cfg = ai_config.load_ai_config(env_path=env_file)
            self.assertEqual(cfg.api_key, 'test-secret-key-123')
            self.assertEqual(cfg.model, 'gemini-3.5-flash-lite')
            self.assertNotIn('test-secret-key-123', repr(cfg))

    def test_02_missing_api_key_raises_config_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / '.env'
            env_file.write_text('GEMINI_API_KEY=GEMINI_API_KEY\n', encoding='utf-8')
            os.environ.pop('GEMINI_API_KEY', None)
            with self.assertRaises(ai_config.AIConfigurationError):
                ai_config.load_ai_config(env_path=env_file)

    def test_03_agent_initializes_and_registers_all_12_tools(self) -> None:
        mock_llm = _RoutingMockLLM()
        agent, _cfg, tools = ai_agent.create_hospital_agent(self.env, llm=mock_llm)
        self.assertIsNotNone(agent)
        names = {t.name for t in tools}
        expected = {
            'get_patient_count',
            'search_patients',
            'get_patient_details',
            'get_doctor_count',
            'search_doctors',
            'get_doctor_details',
            'get_department_count',
            'search_departments',
            'get_department_details',
            'get_appointment_count',
            'search_appointments',
            'get_appointment_statistics',
        }
        self.assertEqual(names, expected)

    def test_04_patient_count_question_calls_tool(self) -> None:
        llm = _RoutingMockLLM()
        answer, _ = ai_agent.ask_hospital_assistant(self.env, 'How many patients are registered?', llm=llm)
        self.assertEqual(llm.called_tools, ['get_patient_count'])
        self.assertIn('RESULT=1', answer)

    def test_05_patient_search_question_calls_tool_and_hides_pii(self) -> None:
        llm = _RoutingMockLLM()
        answer, _ = ai_agent.ask_hospital_assistant(self.env, 'Find patient PAT0002', llm=llm)
        self.assertEqual(llm.called_tools, ['get_patient_details'])
        self.assertIn('Beatrice Alvarez', answer)
        self.assertNotIn('PRIVATE NOTE', answer)
        self.assertNotIn('pat@example.com', answer)

    def test_06_doctor_specialization_question_calls_tool(self) -> None:
        llm = _RoutingMockLLM()
        answer, _ = ai_agent.ask_hospital_assistant(
            self.env, 'Which doctors specialize in Interventional Cardiology?', llm=llm
        )
        self.assertEqual(llm.called_tools, ['search_doctors'])
        self.assertIn('Dr. Aaron Patel', answer)
        self.assertNotIn('doc@example.com', answer)

    def test_07_department_question_calls_tool(self) -> None:
        llm = _RoutingMockLLM()
        answer, _ = ai_agent.ask_hospital_assistant(self.env, 'Show Cardiology department', llm=llm)
        self.assertEqual(llm.called_tools, ['get_department_details'])
        self.assertIn('Cardiology', answer)

    def test_08_appointment_question_calls_tool(self) -> None:
        llm = _RoutingMockLLM()
        answer, _ = ai_agent.ask_hospital_assistant(self.env, 'Show scheduled appointments', llm=llm)
        self.assertEqual(llm.called_tools, ['search_appointments'])
        self.assertIn('2026-12-26T14:00:00+05:00', answer)
        self.assertNotIn('PRIVATE APPT NOTE', answer)

    def test_09_empty_results_handled_cleanly(self) -> None:
        tools = {t.name: t for t in ai_tools.build_hospital_tools(self.env)}
        raw = tools['get_patient_details'].invoke({'patient_code': 'PAT9999'})
        payload = json.loads(raw)
        self.assertTrue(payload['ok'])
        self.assertIsNone(payload['data'])

    def test_10_invalid_arguments_rejected_cleanly(self) -> None:
        tools = {t.name: t for t in ai_tools.build_hospital_tools(self.env)}
        raw = tools['search_patients'].invoke({'priority': 'critical'})
        payload = json.loads(raw)
        self.assertFalse(payload['ok'])
        self.assertIn('Invalid priority', payload['error'])

    def test_11_superuser_env_rejected(self) -> None:
        su_env = _build_fake_env(su=True)
        with self.assertRaises(PermissionError):
            ai_tools.build_hospital_tools(su_env)
        with self.assertRaises(ai_agent.AIAssistantError):
            ai_agent.ask_hospital_assistant(su_env, 'How many patients?', llm=_RoutingMockLLM())

    def test_12_non_hospital_user_rejected(self) -> None:
        unauth_env = _build_fake_env(hospital_user=False)
        with self.assertRaises(PermissionError):
            ai_tools.build_hospital_tools(unauth_env)

    def test_13_no_write_or_sudo_or_sql_in_ai_files(self) -> None:
        for rel in (
            'services/ai_config.py',
            'services/ai_tools.py',
            'services/ai_agent.py',
            'models/ai_assistant.py',
        ):
            path = MODULE_ROOT / rel
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    self.assertNotEqual(node.id, 'SUPERUSER_ID', f'{rel} references SUPERUSER_ID')
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    forbidden = ('sudo', 'execute', 'unlink', 'commit')
                    if rel != 'models/ai_assistant.py':
                        forbidden = ('sudo', 'execute', 'create', 'write', 'unlink', 'commit')
                    self.assertNotIn(node.func.attr, forbidden, f'{rel} calls .{node.func.attr}()')

    def test_14_api_failures_and_empty_question_handled_gracefully(self) -> None:
        with self.assertRaises(ai_agent.AIAssistantError) as ctx:
            ai_agent.ask_hospital_assistant(
                self.env, 'How many patients?', llm=_RoutingMockLLM(fail_exc=RuntimeError('401 invalid api key'))
            )
        self.assertIn('authentication failed', str(ctx.exception).lower())

        with self.assertRaises(ai_agent.AIAssistantError) as ctx2:
            ai_agent.ask_hospital_assistant(
                self.env, 'How many patients?', llm=_RoutingMockLLM(fail_exc=TimeoutError('request timed out'))
            )
        self.assertIn('timed out', str(ctx2.exception).lower())

        with self.assertRaises(ai_agent.AIAssistantError) as ctx3:
            ai_agent.ask_hospital_assistant(self.env, '   ', llm=_RoutingMockLLM())
        self.assertIn('enter a question', str(ctx3.exception).lower())


if __name__ == '__main__':
    unittest.main()
