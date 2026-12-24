# Part of Hospital Management. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class HospitalDepartment(models.Model):
    _name = 'hospital.department'
    _description = 'Hospital Department'
    _order = 'name asc'

    name = fields.Char(string='Department Name', required=True, index=True)
    description = fields.Text(string='Description')
    doctor_ids = fields.One2many(
        comodel_name='hospital.doctor',
        inverse_name='department_id',
        string='Doctors',
    )
    active = fields.Boolean(string='Active', default=True)

    _department_name_unique = models.Constraint(
        'UNIQUE(name)',
        'The department name must be unique.',
    )
