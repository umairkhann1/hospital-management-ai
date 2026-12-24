# Part of Hospital Management. See LICENSE file for full copyright and licensing details.

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class HospitalAppointment(models.Model):
    _name = 'hospital.appointment'
    _description = 'Hospital Appointment'
    _order = 'appointment_date desc, id desc'

    patient_id = fields.Many2one(
        comodel_name='hospital.patient',
        string='Patient',
        required=True,
        ondelete='restrict',
        index=True,
    )
    doctor_id = fields.Many2one(
        comodel_name='hospital.doctor',
        string='Doctor',
        required=True,
        ondelete='restrict',
        index=True,
    )
    appointment_date = fields.Datetime(
        string='Appointment Date',
        required=True,
        default=fields.Datetime.now,
    )
    state = fields.Selection(
        selection=[
            ('scheduled', 'Scheduled'),
            ('completed', 'Completed'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        required=True,
        default='scheduled',
    )
    notes = fields.Text(string='Notes')

    @api.depends('patient_id.name', 'doctor_id.name', 'appointment_date')
    def _compute_display_name(self):
        for record in self:
            patient_name = record.patient_id.name or _('New Patient')
            doctor_name = record.doctor_id.name or _('No Doctor')
            if record.appointment_date:
                local_dt = fields.Datetime.context_timestamp(record, record.appointment_date)
                date_label = local_dt.strftime('%Y-%m-%d %H:%M')
                record.display_name = f'{patient_name} - {doctor_name} ({date_label})'
            else:
                record.display_name = f'{patient_name} - {doctor_name}'

    @api.constrains('doctor_id', 'appointment_date', 'state')
    def _check_doctor_double_booking(self):
        """Prevent double-booking the same doctor at the exact same timestamp while scheduled.

        Note: This validates exact timestamp equality only; it does not check
        duration-based overlapping intervals with different timestamps.
        """
        for record in self:
            if (
                record.state == 'scheduled'
                and record.doctor_id
                and record.appointment_date
            ):
                duplicate_count = self.search_count([
                    ('id', '!=', record.id),
                    ('doctor_id', '=', record.doctor_id.id),
                    ('appointment_date', '=', record.appointment_date),
                    ('state', '=', 'scheduled'),
                ])
                if duplicate_count:
                    raise ValidationError(
                        _(
                            'Doctor %(doctor)s already has a scheduled appointment at this exact date and time.',
                            doctor=record.doctor_id.name,
                        )
                    )

    LOCKED_AFTER_FINAL_FIELDS = ('patient_id', 'doctor_id', 'appointment_date')

    def write(self, vals):
        locked_in_vals = [f for f in self.LOCKED_AFTER_FINAL_FIELDS if f in vals]
        if locked_in_vals:
            for record in self:
                if record.state in ('completed', 'cancelled'):
                    changed = False
                    for field_name in locked_in_vals:
                        if field_name == 'appointment_date':
                            new_dt = fields.Datetime.to_datetime(vals[field_name])
                            if new_dt != record.appointment_date:
                                changed = True
                                break
                        elif vals[field_name] != record[field_name].id:
                            changed = True
                            break
                    if changed:
                        raise UserError(
                            _(
                                'Patient, doctor, and appointment date cannot be changed '
                                'for completed or cancelled appointments.'
                            )
                        )
        return super().write(vals)

    def action_complete(self):
        for record in self:
            if record.state != 'scheduled':
                raise UserError(_('Only scheduled appointments can be marked as completed.'))
        self.write({'state': 'completed'})

    def action_cancel(self):
        for record in self:
            if record.state != 'scheduled':
                raise UserError(_('Only scheduled appointments can be cancelled.'))
        self.write({'state': 'cancelled'})

    def action_reset_scheduled(self):
        for record in self:
            if record.state != 'cancelled':
                raise UserError(_('Only cancelled appointments can be reset to scheduled.'))
        self.write({'state': 'scheduled'})
