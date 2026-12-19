"""Helpers shared by the helpdesk models: settings and differences between Odoo versions."""
from odoo import release

MAJOR = release.version_info[0]

PARAM_PREFIX = 'axs_helpdesk.'

DEFAULTS = {
    'auto_close': False,
    'auto_close_days': 7,
    'auto_close_stage_id': 0,
    'customer_reply_stage_id': 0,
    'staff_reply_stage_id': 0,
    'add_customer_follower': True,
    'portal_attachment_mb': 10.0,
    'portal_close': True,
    'mail_new': True,
    'mail_assign': True,
    'mail_feedback': True,
    'whatsapp': True,
}


def get_param(env, key):
    """Typed helpdesk setting, with its default."""
    params = env['ir.config_parameter'].sudo()
    getter = params.get_param if hasattr(params, 'get_param') else params.get_str
    value = getter(PARAM_PREFIX + key)
    default = DEFAULTS[key]
    if value in (None, False, ''):
        return default
    if isinstance(default, bool):
        return value in ('True', 'true', '1', True)
    if isinstance(default, float):
        try:
            return float(value)
        except ValueError:
            return default
    if isinstance(default, int):
        try:
            return int(float(value))
        except ValueError:
            return default
    return value


def set_param(env, key, value):
    params = env['ir.config_parameter'].sudo()
    setter = params.set_param if hasattr(params, 'set_param') else params.set_str
    setter(PARAM_PREFIX + key, value)


def param_record(env, key, model):
    """Record stored as an id in a setting, or an empty recordset."""
    value = get_param(env, key)
    record = env[model].sudo().browse(int(value or 0))
    return record.exists().sudo(False) if value else env[model]


def groups_field(env):
    """Name of the groups field of res.users: renamed in Odoo 19."""
    return 'group_ids' if 'group_ids' in env['res.users']._fields else 'groups_id'


def group_count(model, domain, groupby):
    """{group id: count} in one query, with the grouping API of each version."""
    if MAJOR >= 17:
        rows = model._read_group(domain, [groupby], ['__count'])
        return {(key.id if hasattr(key, 'id') else key): value for key, value in rows}
    rows = model.read_group(domain, [groupby], [groupby], lazy=False)
    result = {}
    for row in rows:
        key = row[groupby]
        result[key[0] if isinstance(key, (list, tuple)) else key] = row['__count']
    return result


def group_avg(model, domain, groupby, field):
    """{group id: (average, count)} of a numeric field, in one query."""
    if MAJOR >= 17:
        rows = model._read_group(domain, [groupby], ['%s:avg' % field, '__count'])
        return {(key.id if hasattr(key, 'id') else key): (avg or 0.0, count) for key, avg, count in rows}
    rows = model.read_group(domain, [groupby, '%s:avg' % field], [groupby], lazy=False)
    result = {}
    for row in rows:
        key = row[groupby]
        result[key[0] if isinstance(key, (list, tuple)) else key] = (row[field] or 0.0, row['__count'])
    return result


def notify_popup(env, users, title, message, sticky=True, kind='warning'):
    """Pop-up notification in the browser of the given users."""
    bus = env['bus.bus'].sudo()
    payload = {'title': title, 'message': message, 'sticky': sticky, 'type': kind}
    for user in users:
        bus._sendone(user.partner_id, 'simple_notification', payload)


def phone_of(partner):
    """Mobile number of a contact, or the phone number (the mobile field is gone from Odoo 19)."""
    return (getattr(partner, 'mobile', False) or partner.phone or '').strip()
