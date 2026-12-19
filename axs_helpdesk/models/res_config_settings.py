from odoo import api, fields, models

from .tools import DEFAULTS, get_param, set_param

FIELDS = {
    'axd_auto_close': 'auto_close',
    'axd_auto_close_days': 'auto_close_days',
    'axd_add_customer_follower': 'add_customer_follower',
    'axd_portal_attachment_mb': 'portal_attachment_mb',
    'axd_portal_close': 'portal_close',
    'axd_mail_new': 'mail_new',
    'axd_mail_assign': 'mail_assign',
    'axd_mail_feedback': 'mail_feedback',
    'axd_whatsapp': 'whatsapp',
}
STAGES = {
    'axd_auto_close_stage_id': 'auto_close_stage_id',
    'axd_customer_reply_stage_id': 'customer_reply_stage_id',
    'axd_staff_reply_stage_id': 'staff_reply_stage_id',
}


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    axd_auto_close = fields.Boolean('Close Inactive Tickets')
    axd_auto_close_days = fields.Integer('Days Without Customer Reply')
    axd_auto_close_stage_id = fields.Many2one('axd.stage', 'Closing Stage', domain=[('is_closed', '=', True)])
    axd_customer_reply_stage_id = fields.Many2one('axd.stage', 'Stage When the Customer Replies')
    axd_staff_reply_stage_id = fields.Many2one('axd.stage', 'Stage When Staff Replies')
    axd_add_customer_follower = fields.Boolean('Customers Follow Their Tickets')
    axd_portal_attachment_mb = fields.Float('Maximum Attachment Size (MB)')
    axd_portal_close = fields.Boolean('Customers Can Close Tickets')
    axd_mail_new = fields.Boolean('Ticket Received Email')
    axd_mail_assign = fields.Boolean('Assignment Email')
    axd_mail_feedback = fields.Boolean('Feedback Request Email')
    axd_whatsapp = fields.Boolean('WhatsApp Messages')

    @api.model
    def get_values(self):
        values = super().get_values()
        for name, key in FIELDS.items():
            values[name] = get_param(self.env, key)
        for name, key in STAGES.items():
            stage = self.env['axd.stage'].sudo().browse(int(get_param(self.env, key) or 0)).exists()
            values[name] = stage.id or False
        return values

    def set_values(self):
        super().set_values()
        for name, key in FIELDS.items():
            default = DEFAULTS[key]
            value = self[name]
            if isinstance(default, bool):
                value = 'True' if value else 'False'
            else:
                value = repr(max(value or 0, 0))
            set_param(self.env, key, value)
        for name, key in STAGES.items():
            set_param(self.env, key, str(self[name].id) if self[name] else '0')
