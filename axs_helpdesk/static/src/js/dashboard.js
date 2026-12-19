/** @odoo-module **/
/*
 * Helpdesk dashboard: key figures with the change from the period before, open tickets by stage, team and priority,
 * workload per user and the latest tickets. Each tile and row opens the matching tickets.
 *
 * The component renders an empty container; the content is built with plain DOM elements so that the same code runs
 * with every OWL version of Odoo 16 to 20. Texts from the database are always set as text.
 */
import * as owl from "@odoo/owl";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";

let counter = 0;

function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
        if (value === null || value === undefined || value === false) {
            continue;
        }
        if (key.startsWith("on") && typeof value === "function") {
            el.addEventListener(key.slice(2).toLowerCase(), value);
        } else if (key === "text") {
            el.textContent = value;
        } else {
            el.setAttribute(key, value === true ? "" : value);
        }
    }
    for (const child of children.flat()) {
        if (child === null || child === undefined || child === false) {
            continue;
        }
        el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
}

export class AxdDashboard extends owl.Component {
    static template = "axs_helpdesk.Dashboard";

    setup() {
        this.uid = `axd-dashboard-${++counter}`;
        this.orm = this.env.services.orm;
        this.action = this.env.services.action;
        this.period = "month";
        this.teamId = false;
        this.userId = false;
        owl.onMounted(() => {
            this.el = document.querySelector(`[data-axd-dashboard="${this.uid}"]`);
            this.load();
        });
    }

    async load() {
        if (!this.el) {
            return;
        }
        this.el.classList.add("o_axd_loading");
        if (!this.data) {
            this.el.replaceChildren(h("div", { class: "o_axd_dash_empty" },
                h("span", { class: "spinner-border spinner-border-sm", role: "status" }), " ", _t("Loading the dashboard...")));
        }
        this.data = await this.orm.call("axd.dashboard", "axd_data", [this.period, this.teamId, this.userId]);
        this.el.classList.remove("o_axd_loading");
        if (this.el.isConnected) {
            this.draw();
        }
    }

    open(name, domain, resId = false) {
        const action = {
            type: "ir.actions.act_window", name, res_model: "axd.ticket", domain: domain || [],
            views: [[false, "list"], [false, "kanban"], [false, "form"]], target: "current",
        };
        if (resId) {
            action.res_id = resId;
            action.views = [[false, "form"]];
        }
        return this.action.doAction(action);
    }

    scope() {
        const domain = [];
        if (this.data.team_id) {
            domain.push(["team_id", "=", this.data.team_id]);
        }
        if (this.data.user_id) {
            domain.push(["user_id", "=", this.data.user_id]);
        }
        return domain;
    }

    filters() {
        const d = this.data;
        const periods = [["week", _t("7 days")], ["month", _t("30 days")], ["quarter", _t("90 days")], ["year", _t("12 months")]];
        return h("div", { class: "o_axd_dash_filters" },
            h("select", {
                class: "form-select form-select-sm o_axd_dash_team", "aria-label": _t("Team"),
                onChange: (ev) => {
                    this.teamId = Number(ev.target.value) || false;
                    this.load();
                },
            }, h("option", { value: "", text: _t("All teams") }),
            ...d.teams.map((t) => h("option", { value: t.id, text: t.name, selected: t.id === d.team_id }))),
            d.members.length ? h("select", {
                class: "form-select form-select-sm o_axd_dash_user", "aria-label": _t("User"),
                onChange: (ev) => {
                    this.userId = Number(ev.target.value) || false;
                    this.load();
                },
            }, h("option", { value: "", text: _t("All users") }),
            ...d.members.map((u) => h("option", { value: u.id, text: u.name, selected: u.id === d.user_id }))) : null,
            h("div", { class: "btn-group btn-group-sm", role: "group" },
                ...periods.map(([key, label]) => h("button", {
                    type: "button", class: `btn ${d.period === key ? "btn-primary" : "btn-outline-secondary"} o_axd_period_${key}`,
                    onClick: () => {
                        this.period = key;
                        this.load();
                    },
                }, label))),
            h("button", { type: "button", class: "btn btn-sm btn-outline-secondary o_axd_dash_refresh", onClick: () => this.load() },
                _t("Refresh")),
            h("button", {
                type: "button", class: "btn btn-sm btn-primary o_axd_dash_new",
                onClick: () => this.action.doAction({
                    type: "ir.actions.act_window", res_model: "axd.ticket", views: [[false, "form"]], target: "current",
                    context: this.data.team_id ? { default_team_id: this.data.team_id } : {},
                }),
            }, _t("New Ticket")));
    }

    bars(title, rows, cls, field) {
        const max = Math.max(1, ...rows.map((r) => r.count));
        return h("section", { class: `o_axd_dash_section ${cls}` }, h("h2", { text: title }),
            rows.length ? rows.map((row) => h("button", {
                type: "button", class: "o_axd_dash_bar",
                onClick: () => this.open(`${title}: ${row.name}`, [...this.scope(), ["is_closed", "=", false], [field, "=", row.id]]),
            },
            h("span", { class: "o_axd_dash_bar_label", text: row.name }),
            h("span", { class: "o_axd_dash_bar_track" }, h("span", { class: "o_axd_dash_bar_fill", style: `width: ${Math.round(row.count * 100 / max)}%` })),
            h("strong", { text: String(row.count) }))) : h("p", { class: "text-muted mb-0", text: _t("No open ticket.") }));
    }

    draw() {
        const d = this.data;
        const head = h("div", { class: "o_axd_dash_head" },
            h("div", {},
                h("h1", { text: _t("Helpdesk") }),
                h("div", { class: "text-muted small", text: d.manager ? _t("All teams, compared to the period before")
                    : d.leader ? _t("Your teams, compared to the period before") : _t("Your tickets, compared to the period before") })),
            this.filters());

        const cards = h("div", { class: "o_axd_dash_cards" }, ...d.cards.map((card) => h("button", {
            type: "button", class: `o_axd_dash_card o_axd_dash_card_${card.key}`, disabled: card.domain ? false : true,
            onClick: () => card.domain && this.open(card.label, card.domain),
        },
        h("span", { class: "o_axd_dash_label", text: card.label }),
        h("span", { class: "o_axd_dash_value", text: `${card.value}${card.suffix && card.value !== "-" ? card.suffix : ""}` }),
        card.change === null ? h("span", { class: "o_axd_dash_change text-muted", text: "" })
            : h("span", { class: `o_axd_dash_change ${card.change >= 0 ? "o_axd_up" : "o_axd_down"}`, text: `${card.change >= 0 ? "+" : ""}${card.change}%` }))));

        const users = h("section", { class: "o_axd_dash_section o_axd_dash_users" }, h("h2", { text: _t("Workload") }),
            d.users.length ? h("table", { class: "table table-sm table-hover mb-0" },
                h("thead", {}, h("tr", {}, h("th", { text: _t("User") }), h("th", { class: "text-end", text: _t("Open") }),
                    h("th", { class: "text-end", text: _t("SLA failed") }), h("th", { class: "text-end", text: _t("Closed") }),
                    d.leader ? h("th", { class: "text-end", text: _t("Rating") }) : null)),
                h("tbody", {}, ...d.users.map((u) => h("tr", {
                    class: "o_axd_click",
                    onClick: () => this.open(u.name, [...this.scope().filter((l) => l[0] !== "user_id"), ["is_closed", "=", false], ["user_id", "=", u.id]]),
                }, h("td", { text: u.name }), h("td", { class: "text-end", text: String(u.open) }),
                h("td", { class: `text-end ${u.overdue ? "text-danger fw-bold" : ""}`, text: String(u.overdue) }),
                h("td", { class: "text-end", text: String(u.closed) }),
                d.leader ? h("td", { class: "text-end", text: u.rating === null ? "-" : `${u.rating} / 5` }) : null))))
                : h("p", { class: "text-muted mb-0", text: _t("No ticket in this period.") }));

        const slaLabel = { none: _t("No SLA"), ongoing: _t("On track"), reached: _t("Met"), failed: _t("Failed") };
        const recent = h("section", { class: "o_axd_dash_section" }, h("h2", { text: _t("Latest tickets") }),
            d.recent.length ? h("table", { class: "table table-sm table-hover mb-0" },
                h("thead", {}, h("tr", {}, ...[_t("Ticket"), _t("Subject"), _t("Customer"), _t("Assigned to"), _t("Stage"), _t("SLA"), _t("Created")]
                    .map((label) => h("th", { text: label })))),
                h("tbody", {}, ...d.recent.map((r) => h("tr", { class: "o_axd_click", onClick: () => this.open(r.name, [], r.id) },
                    h("td", { text: r.name }), h("td", { text: r.subject }), h("td", { text: r.customer }), h("td", { text: r.user }),
                    h("td", { text: r.stage }),
                    h("td", {}, h("span", { class: `badge o_axd_sla_${r.sla}`, text: slaLabel[r.sla] || "" })),
                    h("td", { text: r.date })))))
                : h("p", { class: "text-muted mb-0", text: _t("No ticket yet.") }));

        this.el.replaceChildren(h("div", { class: "o_axd_dash_inner" }, head, cards,
            h("div", { class: "o_axd_dash_grid" },
                this.bars(_t("Open tickets by stage"), d.by_stage, "o_axd_dash_stages", "stage_id"),
                this.bars(_t("Open tickets by team"), d.by_team, "o_axd_dash_teams", "team_id"),
                this.bars(_t("Open tickets by priority"), d.by_priority, "o_axd_dash_priorities", "priority_id")),
            users, recent));
    }
}

registry.category("actions").add("axd_dashboard", AxdDashboard);
