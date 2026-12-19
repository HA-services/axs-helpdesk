from odoo import fields, models


class AxdTicketType(models.Model):
    _name = 'axd.ticket.type'
    _description = 'Helpdesk Ticket Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    portal_visible = fields.Boolean('Customers Can Choose', default=True,
                                    help='Offer this type in the ticket form of the customer portal.')


class AxdSubject(models.Model):
    _name = 'axd.subject'
    _description = 'Helpdesk Subject Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class AxdTag(models.Model):
    _name = 'axd.tag'
    _description = 'Helpdesk Tag'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    color = fields.Integer()
    active = fields.Boolean(default=True)

    _sql_constraints = [('name_uniq', 'unique (name)', 'This tag already exists.')]


class AxdCategory(models.Model):
    _name = 'axd.category'
    _description = 'Helpdesk Category'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    subcategory_ids = fields.One2many('axd.subcategory', 'category_id', 'Sub-categories')


class AxdSubcategory(models.Model):
    _name = 'axd.subcategory'
    _description = 'Helpdesk Sub-category'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    category_id = fields.Many2one('axd.category', 'Category', required=True, ondelete='cascade')


class AxdPriority(models.Model):
    _name = 'axd.priority'
    _description = 'Helpdesk Priority'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10, help='Lower numbers come first.')
    color = fields.Integer()
    active = fields.Boolean(default=True)
    is_default = fields.Boolean('Default', help='Priority of new tickets when none is chosen.')
