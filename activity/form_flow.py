"""可填写表单的公共流程（打开 → 存草稿 → 确认卡 → 生成 docx）。

2026-08-30（v0.4.1）从 `chat_activity.py` 抽出来：用户拍板「会话界面只要展开了，
没有任何一个界面的优先级比它高，新开的功能直接占用别的页面的位置」——
合同表单从此开在**工作区**（activity/form_activity.py），不再占会话。
对话页保留同一套方法（继承本 Mixin）供既有测试与兜底路径用，口径只有一份。

宿主要提供：`_add(widget)`、`_scroll_to_bottom()`、`_form_cards: dict`、
`notify_stage_changed()`；可选 `_drop_empty_hint()`。
"""

from __future__ import annotations


class FormFlowMixin:
    """表单流程。提交仍过确认卡片（铁律 2）：人填的也要回显终值再产文件。"""

    #: 结果文案里「在哪里打开」的说法（对话页覆写成「会话」）
    _FORM_WHERE = "工作区"

    def open_form(self, form_key: str = "contract", order_id: int | None = None) -> str:
        """直出一张可填写的表单。返回中文结果（AI 开表单时会回灌）。"""
        from bll import readout as readout_mod
        from bll.forms import load_draft, load_form_spec
        from bll.store import db
        from ui.widgets.chat_form import FormCard

        try:
            conn = db.connect()
        except OSError as exc:
            return f"打不开数据库：{exc}"
        try:
            if order_id is None:
                row = conn.execute(
                    "SELECT id FROM orders ORDER BY id DESC LIMIT 1").fetchone()
                order_id = int(row["id"]) if row else None
            spec = load_form_spec(form_key, conn=conn, order_id=order_id)
            if spec is None:
                return f"没有叫「{form_key}」的表单。"
            draft, when = load_draft(conn, form_key, order_id=order_id)
            # 「从文件读出来的信息」核对面板的料（2026-09-08 用户第 2 条）。
            # 库在这里开、这里关；FormCard 只负责摆，不碰库（铁律 9）。
            try:
                entries = (readout_mod.order_readout(conn, order_id)
                           if order_id is not None else [])
            except Exception:  # noqa: BLE001 - 核对面板取不到不该拦住表单本身
                entries = []
        finally:
            conn.close()

        drop_hint = getattr(self, "_drop_empty_hint", None)
        if callable(drop_hint):
            drop_hint()
        card = FormCard(spec, readout=entries)
        card.offer_draft(when)
        card.saved.connect(lambda v, k=form_key, o=order_id: self._save_form_draft(k, o, v))
        card.submitted.connect(lambda v, s=spec: self._confirm_form(s, v))
        card.cancelled.connect(lambda c=card: c.set_result("已取消，什么都没生成。"))
        card.load_draft_requested.connect(lambda c=card, d=draft: c.set_values(d))
        self._add(card)
        self._form_cards[form_key] = card
        self._scroll_to_bottom()

        where = (f"已在{self._FORM_WHERE}里打开「{spec.title}」表单，"
                 "点表单上的「从文件读出来的信息」可以核对文件里读到的每一项。")
        blank = spec.missing_required()
        if blank:
            return (where + f" 其中 {len(blank)} 项必填还带不出来"
                    f"（{'、'.join(f.label for f in blank)}），需要人工填。")
        advised = spec.missing_advised()
        if advised:
            # 建议填的缺项**不拦**生成（2026-09-08 用户：硬约束只有产品参数），但要说出来
            return (where + f" 有 {len(advised)} 项合同上的信息还带不出来"
                    f"（{'、'.join(f.label for f in advised)}），"
                    "填了更完整，不填也能生成（文书里照样空着）。")
        return where + " 能带的都带出来了，请核对后生成。"

    def _save_form_draft(self, form_key: str, order_id, values: dict) -> None:
        from bll.forms import save_draft
        from bll.store import db

        card = self._form_cards.get(form_key)
        try:
            conn = db.connect()
        except OSError as exc:
            if card is not None:
                card._problem.setText(f"草稿存不下来：{exc}")   # noqa: SLF001
                card._problem.show()                            # noqa: SLF001
            return
        try:
            save_draft(conn, form_key, values, order_id=order_id)
        finally:
            conn.close()
        if card is not None:
            card.offer_draft("刚刚")

    def _confirm_form(self, spec, values: dict) -> None:
        """**提交仍过确认闸门**：把最终值原样回显，确认才产出（铁律 2）。

        表单是人填的没错，但产出的是要签出去的正式单据，值得再看一眼。
        合同表单（2026-09-05）：选填项没答的不回显「未提供」刷屏，只列答了的与必填项。
        """
        from ui.widgets.chat_bubbles import ConfirmCard

        fields = {f.key: f for f in spec.all_fields()}
        lines = []
        for k, v in values.items():
            fld = fields.get(k)
            label = fld.label if fld is not None else k
            if not str(v or "").strip() and fld is not None and not fld.required:
                continue
            lines.append(f"{label}：{v or '未提供'}")
        if spec.key == "contract" and spec.order_id is not None:
            lines.append("产品表、合计与大写：按这一单的料单明细与最新报价自动填入。")
        # 「建议填」的缺项在这里说一次（2026-09-08 用户：硬约束只有产品参数，
        # 所以表单不拦，但人按下确认之前得知道文书上哪几格是空的）
        advice = spec.advice_text()
        if advice:
            lines.append(advice)
        card = ConfirmCard(f"生成{spec.title}",
                           "确认之后会生成 Word 文件，请核对以下内容：",
                           chr(10).join(lines))
        card.decided.connect(lambda ok, s=spec, v=values: self._do_generate(s, v, ok))
        self._add(card)
        self._scroll_to_bottom()

    def _do_generate(self, spec, values: dict, approved: bool) -> None:
        card = self._form_cards.get(spec.key)
        if not approved:
            if card is not None:
                card.set_result("已取消，没有生成文件。")
            return
        try:
            if spec.key == "contract" and spec.order_id is not None:
                # 合同版订单文书：按单号取明细与报价，模板是客户的原版合同（2026-09-05 第 3 条）
                path, note = self._render_contract(spec, values)
            else:
                from bll.exports_docx import render_form_docx

                labels = {f.key: f.label for f in spec.all_fields()}
                path, note = render_form_docx(
                    values, title=spec.title, template_name=spec.template, labels=labels)
        except (RuntimeError, ValueError, PermissionError) as exc:
            if card is not None:
                card.set_result(str(exc))
            return
        except OSError as exc:
            if card is not None:
                card.set_result(f"文件写不出去：{exc}")
            return
        if card is not None:
            card.set_result(f"已生成：{path}{chr(10)}{note}")
        from ui.widgets.chat_bubbles import NoticeLine

        self._add(NoticeLine(f"已生成{spec.title}：{path}"))
        self.notify_stage_changed()
        self._scroll_to_bottom()

    def _render_contract(self, spec, values: dict):
        """合同版订单文书。返回 (路径, 说明)；缺项并进说明里（文书里空着，不编）。"""
        from bll.exports_contract import render_contract_docx
        from bll.store import db

        conn = db.connect()
        try:
            path, missing, note = render_contract_docx(conn, int(spec.order_id), values)
        finally:
            conn.close()
        if missing:
            note += "　要注意（文书里空着，补齐后再发给客户）：" + "；".join(missing)
        return path, note
