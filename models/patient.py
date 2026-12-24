# Part of Hospital Management. See LICENSE file for full copyright and licensing details.

import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

EMAIL_REGEX = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class HospitalPatient(models.Model):
    _name = 'hospital.patient'
    _description = 'Hospital Patient'
    _order = 'registration_date desc, id desc'

    name = fields.Char(string='Name', required=True, index=True)
    patient_id = fields.Char(
        string='Patient ID',
        copy=False,
        readonly=True,
        index=True,
    )
    age = fields.Integer(string='Age')
    gender = fields.Selection(
        selection=[
            ('male', 'Male'),
            ('female', 'Female'),
            ('other', 'Other'),
        ],
        string='Gender',
    )
    phone = fields.Char(string='Phone')
    email = fields.Char(string='Email')
    registration_date = fields.Date(
        string='Registration Date',
        required=True,
        default=fields.Date.context_today,
    )
    priority = fields.Selection(
        selection=[
            ('normal', 'Normal'),
            ('medium', 'Medium'),
            ('high', 'High'),
        ],
        string='Priority',
        required=True,
        default='normal',
    )
    notes = fields.Text(string='Notes')

    _patient_id_unique = models.Constraint(
        'UNIQUE(patient_id)',
        'The Patient ID must be unique.',
    )
    _patient_id_not_empty = models.Constraint(
        "CHECK(patient_id IS NOT NULL AND TRIM(patient_id) <> '')",
        'The Patient ID cannot be empty.',
    )
    _patient_age_non_negative = models.Constraint(
        'CHECK(age IS NULL OR age >= 0)',
        'Age cannot be negative.',
    )

    @api.depends('name', 'patient_id')
    def _compute_display_name(self):
        for record in self:
            if record.patient_id and record.name:
                record.display_name = f'[{record.patient_id}] {record.name}'
            else:
                record.display_name = record.name or record.patient_id or ''

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            raw_id = vals.get('patient_id')
            if not raw_id or (isinstance(raw_id, str) and not raw_id.strip()):
                sequence_code = self.env['ir.sequence'].next_by_code('hospital.patient')
                if not sequence_code:
                    raise ValidationError(
                        _('Patient ID sequence (hospital.patient) is missing or inactive.')
                    )
                vals['patient_id'] = sequence_code
            elif isinstance(raw_id, str):
                vals['patient_id'] = raw_id.strip()
        return super().create(vals_list)

    @api.constrains('age')
    def _check_age(self):
        for record in self:
            if record.age and (record.age < 0 or record.age > 150):
                raise ValidationError(_('Age must be between 0 and 150.'))

    @api.constrains('email')
    def _check_email(self):
        for record in self:
            if record.email and not EMAIL_REGEX.match(record.email.strip()):
                raise ValidationError(_('Please enter a valid email address for the patient.'))
