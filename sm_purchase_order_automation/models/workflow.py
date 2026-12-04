from odoo import fields, models, _
from odoo.exceptions import UserError
from odoo.tools import clean_context


class ResCompany(models.Model):
    _inherit = "res.company"

    sm_purchase_create_bill = fields.Boolean(string="Create Supplier Bill", groups="purchase.group_purchase_manager")
    sm_purchase_post_bill = fields.Boolean(string="Validate Supplier Bills", groups="purchase.group_purchase_manager")
    sm_purchase_done_receipt = fields.Boolean(string="Is Purchase Delivery Set to Done", groups="purchase.group_purchase_manager")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sm_purchase_create_bill = fields.Boolean(related="company_id.sm_purchase_create_bill", readonly=False)
    sm_purchase_post_bill = fields.Boolean(related="company_id.sm_purchase_post_bill", readonly=False)
    sm_purchase_done_receipt = fields.Boolean(related="company_id.sm_purchase_done_receipt", readonly=False)


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def button_approve(self, force=False):
        self.check_access("write")
        if self:
            self.env.cr.execute("SELECT id FROM purchase_order WHERE id IN %s ORDER BY id FOR UPDATE", [tuple(sorted(self.ids))])
            self.invalidate_recordset()
            self.check_access("write")
        pending = self.filtered(lambda order: order.state in ("draft", "sent", "to approve"))
        with self.env.cr.savepoint():
            result = super().button_approve(force=force)
            for order in pending.filtered(lambda order: order.state in ("purchase", "done")):
                company = order.company_id
                settings = company.sudo()
                if settings.sm_purchase_done_receipt:
                    for picking in order.picking_ids.filtered(lambda item: item.state not in ("done", "cancel") and item.picking_type_id.code == "incoming"):
                        picking.check_access("write")
                        moves = picking.move_ids.filtered(lambda item: item.state not in ("done", "cancel"))
                        if any(move.product_id.tracking in ("lot", "serial") for move in moves):
                            raise UserError(_("Automatic receipt cannot invent lot or serial numbers. Disable automatic receipt and validate this order manually."))
                        for move in moves:
                            move.write({"quantity": move.product_uom_qty, "picked": True})
                        picking.button_validate()
                        if picking.state != "done":
                            raise UserError(_("This receipt requires an interactive validation step. Disable automatic receipt and validate it manually."))
                order = order.with_context(clean_context(self.env.context)).with_company(company)
                if settings.sm_purchase_create_bill and any(line.qty_to_invoice > 0 for line in order.order_line if not line.display_type):
                    order.action_create_invoice()
                if settings.sm_purchase_post_bill:
                    for bill in order.invoice_ids.filtered(lambda move: move.move_type == "in_invoice" and move.state == "draft"):
                        if not bill.invoice_date:
                            bill.invoice_date = fields.Date.context_today(bill)
                        bill.action_post()
        return result
