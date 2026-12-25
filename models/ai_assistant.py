# Part of Hospital Management. See LICENSE file for full copyright and licensing details.

from odoo import _, fields, models

from ..services.ai_agent import AIAssistantError, ask_hospital_assistant


class HospitalAIAssistant(models.TransientModel):
    _name = 'hospital.ai.assistant'
    _description = 'Hospital AI Assistant'

    question = fields.Text(
        string='Question',
        required=True,
        help='Ask a read-only question about patients, doctors, departments, or appointments.',
    )
    answer = fields.Text(
        string='Assistant Answer',
        readonly=True,
    )
    error_message = fields.Text(
        string='Error',
        readonly=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Ready'),
            ('answered', 'Answered'),
            ('error', 'Error'),
        ],
        string='Status',
        default='draft',
        readonly=True,
    )
    model_name = fields.Char(
        string='Model',
        readonly=True,
    )
    asked_at = fields.Datetime(
        string='Answered At',
        readonly=True,
    )

    def _reopen_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('AI Assistant'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_ask_assistant(self):
        """Send the user's question to the read-only LangGraph + Gemini agent."""
        self.ensure_one()
        if not (self.question or '').strip():
            self.write({
                'answer': False,
                'error_message': _('Please enter a question before asking the assistant.'),
                'state': 'error',
                'model_name': False,
                'asked_at': fields.Datetime.now(),
            })
            return self._reopen_wizard()

        try:
            answer_text, used_model = ask_hospital_assistant(self.env, self.question)
            self.write({
                'answer': answer_text,
                'error_message': False,
                'state': 'answered',
                'model_name': used_model,
                'asked_at': fields.Datetime.now(),
            })
        except AIAssistantError as exc:
            self.write({
                'answer': False,
                'error_message': str(exc),
                'state': 'error',
                'model_name': False,
                'asked_at': fields.Datetime.now(),
            })
        except Exception:  # noqa: BLE001
            self.write({
                'answer': False,
                'error_message': _('An unexpected error occurred while processing your question.'),
                'state': 'error',
                'model_name': False,
                'asked_at': fields.Datetime.now(),
            })

        return self._reopen_wizard()

    def action_clear(self):
        """Clear the current question and response."""
        self.ensure_one()
        self.write({
            'question': False,
            'answer': False,
            'error_message': False,
            'state': 'draft',
            'model_name': False,
            'asked_at': False,
        })
        return self._reopen_wizard()
