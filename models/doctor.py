# Part of Hospital Management. See LICENSE file for full copyright and licensing details.

import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

EMAIL_REGEX = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class HospitalDoctor(models.Model):
    _name = 'hospital.doctor'
    _description = 'Hospital Doctor'
    _order = 'name asc, id asc'

    name = fields.Char(string='Name', required=True, index=True)
    doctor_id = fields.Char(
        string='Doctor ID',
        copy=False,
        readonly=True,
        index=True,
    )
    specialization = fields.Char(string='Specialization')
    phone = fields.Char(string='Phone')
    email = fields.Char(string='Email')
    department_id = fields.Many2one(
        comodel_name='hospital.department',
        string='Department',
        ondelete='set null',
        index=True,
    )

    _doctor_id_unique = models.Constraint(
        'UNIQUE(doctor_id)',
        'The Doctor ID must be unique.',
    )
    _doctor_id_not_empty = models.Constraint(
        "CHECK(doctor_id IS NOT NULL AND TRIM(doctor_id) <> '')",
        'The Doctor ID cannot be empty.',
    )

    @api.depends('name', 'doctor_id')
    def _compute_display_name(self):
        for record in self:
            if record.doctor_id and record.name:
                record.display_name = f'[{record.doctor_id}] {record.name}'
            else:
                record.display_name = record.name or record.doctor_id or ''

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            raw_id = vals.get('doctor_id')
            if not raw_id or (isinstance(raw_id, str) and not raw_id.strip()):
                sequence_code = self.env['ir.sequence'].next_by_code('hospital.doctor')
                if not sequence_code:
                    raise ValidationError(
                        _('Doctor ID sequence (hospital.doctor) is missing or inactive.')
                    )
                vals['doctor_id'] = sequence_code
            elif isinstance(raw_id, str):
                vals['doctor_id'] = raw_id.strip()
        return super().create(vals_list)

    @api.constrains('email')
    def _check_email(self):
        for record in self:
            if record.email and not EMAIL_REGEX.match(record.email.strip()):
                raise ValidationError(_('Please enter a valid email address for the doctor.'))
