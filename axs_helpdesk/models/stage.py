from odoo import fields, models


class AxdStage(models.Model):
    _name = 'axd.stage'
    _description = 'Helpdesk Stage'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    fold = fields.Boolean('Folded in Kanban')
    is_closed = fields.Boolean('Closing Stage', help='Tickets in this stage are solved or closed. The closing date is '
                                                     'set and the customer can be asked for feedback.')
    team_ids = fields.Many2many('axd.team', 'axd_stage_team_rel', 'stage_id', 'team_id', 'Teams',
                                help='Teams that use this stage. Leave empty to use it for every team.')
    template_id = fields.Many2one('mail.template', 'Email Template', domain=[('model', '=', 'axd.ticket')],
                                  help='Email sent to the customer when a ticket enters this stage.')
    group_ids = fields.Many2many('res.groups', 'axd_stage_group_rel', 'stage_id', 'group_id', 'Allowed Groups',
                                 help='Only members of these groups can move a ticket into this stage. Leave empty '
                                      'to allow every helpdesk user.')
    next_stage_ids = fields.Many2many('axd.stage', 'axd_stage_next_rel', 'stage_id', 'next_id', 'Next Stages',
                                      help='Stages a ticket can move to from this stage. Leave empty to allow any '
                                           'stage. Helpdesk managers can always move tickets freely.')
    description = fields.Text(translate=True)
