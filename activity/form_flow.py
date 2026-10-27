"""可填写表单的公共流程（打开 → 存草稿 → 确认卡 → 生成 docx）。

2026-08-30（v0.4.1）从 `chat_activity.py` 抽出来：用户拍板「会话界面只要展开了，
没有任何一个界面的优先级比它高，新开的功能直接占用别的页面的位置」——
合同表单从此开在**工作区**（activity/form_activity.py），不再占会话。
对话页保留同一套方法（继承本 Mixin）供既有测试与兜底路径用，口径只有一份。

2026-10-15 用户：界面上不留提醒（铁律 12 延伸）——打开表单那句只说开了哪张、按哪一单、哪几项带不出来
（「需要人工填」「填了更完整……」「请核对后生成」「点表单上的……可以核对」删了）；确认卡不再摆
「按料单明细与最新报价自动填入」那句说明与「空着的：」那一行；生成结果后面不再接「单据里空着的：」。

宿主要提供：`_add(widget)`、`_scroll_to_bottom()`、`_form_cards: dict`、
`notify_stage_changed()`；可选 `_drop_empty_hint()`。
"""

from __future__ import annotations

from bll import errtext
from bll.forms import CONTRACT_FORMATS
from bll.forms_render import CANCELLED_SAID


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
            # 返回值回给 AI / 调用方；页面本身也得有一句，不然工作区切过来是空的（2026-09-15）
            said = f"打不开数据库：{errtext.said(exc)}"
            if hasattr(self, "_add"):
                from ui.widgets.chat_bubbles import NoticeLine

                self._add(NoticeLine(said, kind="error"))
            return said
        picked_newest = False
        try:
            if order_id is None:
                # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只从他看得见的单里挑（`bll/forms.newest_order_id`，
                # 网页版表单页同一份）
                from bll.forms import newest_order_id

                order_id = newest_order_id(conn)
                # 没点名哪一单就按最新录入的那一单预填——这是替人选的，要说出来（P5 复核）
                picked_newest = order_id is not None
            spec = load_form_spec(form_key, conn=conn, order_id=order_id)
            if spec is None:
                from bll.forms import no_form_said

                return no_form_said(form_key)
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
        # 回调里带上**这一张**卡：同一种表单可以为不同的单各开一张（2026-09-24 P5，交付页
        # 「生成合同文书」按当前单开），按表单名去 `_form_cards` 里找只找得到最后开的那张，
        # 结果与草稿提示就会写到别的单的卡上
        card.saved.connect(lambda v, k=form_key, o=order_id, c=card:
                           self._save_form_draft(k, o, v, card=c))
        card.submitted.connect(lambda v, s=spec, c=card: self._confirm_form(s, v, card=c))
        card.cancelled.connect(lambda c=card: c.set_result(CANCELLED_SAID))
        card.load_draft_requested.connect(lambda c=card, d=draft: c.set_values(d))
        self._add(card)
        self._form_cards[form_key] = card
        self._scroll_to_bottom()

        # 那一句只此一处：`bll/forms.open_said`（2026-10-26 网页版第 2 期挪过去，网页版表单页同一份）
        from bll.forms import open_said

        return open_said(spec, where=self._FORM_WHERE, picked_newest=picked_newest)

    def _save_form_draft(self, form_key: str, order_id, values: dict, *, card=None) -> None:
        from bll.forms import DRAFT_JUST_NOW, draft_failed, save_draft
        from bll.store import db

        card = card if card is not None else self._form_cards.get(form_key)
        try:
            conn = db.connect()
        except OSError as exc:
            if card is not None:
                card._problem.setText(draft_failed(errtext.said(exc)))   # noqa: SLF001
                card._problem.show()                            # noqa: SLF001
            return
        try:
            save_draft(conn, form_key, values, order_id=order_id)
        finally:
            conn.close()
        if card is not None:
            card.offer_draft(DRAFT_JUST_NOW)

    def _confirm_form(self, spec, values: dict, *, card=None) -> None:
        """**提交仍过确认闸门**：把最终值原样回显，确认才产出（铁律 2）。

        表单是人填的没错，但产出的是要签出去的正式单据，值得再看一眼。
        合同表单（2026-09-05）：选填项没答的不回显「未提供」刷屏，只列答了的与必填项。
        """
        from bll.forms import confirm_lines, confirm_name
        from ui.widgets.chat_bubbles import ConfirmCard

        # 回显哪几行只此一处：`bll/forms.confirm_lines`（2026-10-26 网页版第 2 期挪过去，网页版表单页的确认窗同一份）
        lines = confirm_lines(spec, values)
        # 「建议填」的缺项原先在这里列一行「空着的：…」（2026-09-08），2026-10-15 用户「检查所有页面上的
        # 提醒文字，全删」之后不摆了；产品表、合计「按料单明细与最新报价自动填入」那句说明同样删了。
        # 卡片上只有问题（标题）与要写进去的值（2026-09-28 铁律 12：原先那句
        # 「确认之后会生成文件，请核对以下内容：」与「合同是另一种单据：……右键……」都删了）
        confirm = ConfirmCard(confirm_name(spec), "", chr(10).join(lines))
        confirm.decided.connect(lambda ok, s=spec, v=values, c=card:
                                self._do_generate(s, v, ok, card=c))
        self._add(confirm)
        self._scroll_to_bottom()

    def _do_generate(self, spec, values: dict, approved: bool, *, card=None) -> None:
        """确认之后出单据。出哪几份、出错怎么说只此一处：`bll/forms_render.generate`（2026-10-26 网页版第 2 期
        挪过去，网页版表单页同一份）——合同两种版式、订单 Excel、别的表单 docx；没登录说「打不开数据库」不说
        「文件写不出去」（DbUnavailable 是 OSError 子类，2026-09-15）。"""
        from bll.forms_render import DECLINED_SAID, generate, generated_said, notice_said

        card = card if card is not None else self._form_cards.get(spec.key)
        if not approved:
            if card is not None:
                card.set_result(DECLINED_SAID)
            return
        outcome = generate(spec, values)
        if not outcome.ok:
            if card is not None:
                card.set_result(outcome.said)
            return
        if card is not None:
            card.set_result(generated_said([str(p) for p in outcome.paths], outcome.note))
        from ui.widgets.chat_bubbles import NoticeLine

        for path in outcome.paths:
            self._add(NoticeLine(notice_said(spec, path)))
        self.notify_stage_changed()
        self._scroll_to_bottom()

    #: 表单「合同版式」的选项 → 出哪几种版式：只此一处 `bll/forms.CONTRACT_FORMATS`（2026-10-26 挪过去），这里转引
    _FORMATS = CONTRACT_FORMATS

    def _render_order(self, spec, values: dict):
        """订单（Excel）。返回 (路径列表, 说明)。转调 `bll/forms_render.render_order_doc`（缺项单据里照样空着、不编）。"""
        from bll.forms_render import render_order_doc

        return render_order_doc(int(spec.order_id), values)

    def _render_contract(self, spec, values: dict):
        """合同版订单文书。返回 (路径列表, 说明)。转调 `bll/forms_render.render_contract_docs`：
        `xlsx` = 厂里的《加工承揽合同》（逐片明细，客户签字盖章回传的就是这一份），`docx` = 客户那份大合同；
        取数是同一份（`exports_order.collect_order_sheet`），**一份出不来不该把另一份也拖掉**，都失败才抛。"""
        from bll.forms_render import render_contract_docs

        return render_contract_docs(int(spec.order_id), values)
