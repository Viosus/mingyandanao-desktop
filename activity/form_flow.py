"""可填写表单的公共流程（打开 → 存草稿 → 确认卡 → 生成 docx）。

2026-08-30（v0.4.1）从 `chat_activity.py` 抽出来：用户拍板「会话界面只要展开了，
没有任何一个界面的优先级比它高，新开的功能直接占用别的页面的位置」——
合同表单从此开在**工作区**（activity/form_activity.py），不再占会话。
对话页保留同一套方法（继承本 Mixin）供既有测试与兜底路径用，口径只有一份。

宿主要提供：`_add(widget)`、`_scroll_to_bottom()`、`_form_cards: dict`、
`notify_stage_changed()`；可选 `_drop_empty_hint()`。
"""

from __future__ import annotations

from bll import errtext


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
                row = conn.execute(
                    "SELECT id FROM orders ORDER BY id DESC LIMIT 1").fetchone()
                order_id = int(row["id"]) if row else None
                # 没点名哪一单就按最新录入的那一单预填——这是替人选的，要说出来（P5 复核）
                picked_newest = order_id is not None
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
        # 回调里带上**这一张**卡：同一种表单可以为不同的单各开一张（2026-09-24 P5，交付页
        # 「生成合同文书」按当前单开），按表单名去 `_form_cards` 里找只找得到最后开的那张，
        # 结果与草稿提示就会写到别的单的卡上
        card.saved.connect(lambda v, k=form_key, o=order_id, c=card:
                           self._save_form_draft(k, o, v, card=c))
        card.submitted.connect(lambda v, s=spec, c=card: self._confirm_form(s, v, card=c))
        card.cancelled.connect(lambda c=card: c.set_result("已取消，什么都没生成。"))
        card.load_draft_requested.connect(lambda c=card, d=draft: c.set_values(d))
        self._add(card)
        self._form_cards[form_key] = card
        self._scroll_to_bottom()

        where = (f"已在{self._FORM_WHERE}里打开「{spec.title}」表单，"
                 "点表单上的「从文件读出来的信息」可以核对文件里读到的每一项。")
        if picked_newest:
            where += " 没有指定哪一单，按最新录入的那一单预填，不对的话先在资源里双击进那一单的文件夹再开。"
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

    def _save_form_draft(self, form_key: str, order_id, values: dict, *, card=None) -> None:
        from bll.forms import save_draft
        from bll.store import db

        card = card if card is not None else self._form_cards.get(form_key)
        try:
            conn = db.connect()
        except OSError as exc:
            if card is not None:
                card._problem.setText(f"草稿存不下来：{errtext.said(exc)}")   # noqa: SLF001
                card._problem.show()                            # noqa: SLF001
            return
        try:
            save_draft(conn, form_key, values, order_id=order_id)
        finally:
            conn.close()
        if card is not None:
            card.offer_draft("刚刚")

    def _confirm_form(self, spec, values: dict, *, card=None) -> None:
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
            which = self._FORMATS.get(str(values.get("doc_format") or "").strip(),
                                      ("xlsx", "docx"))
            from bll.exports_contract_xls import wants_detail

            names = {"xlsx": "加工承揽合同（Excel）" + ("+明细" if wants_detail(values) else ""),
                     "docx": "大合同（Word）"}
            lines.append("会生成：" + "、".join(names[k] for k in which))
        elif spec.key == "order" and spec.order_id is not None:
            lines.append("明细、合计、合计金额与应付余额：按这一单的料单明细与最新报价自动填入。")
            lines.append("会生成：订单（Excel）")
        # 「建议填」的缺项在这里说一次（2026-09-08 用户：硬约束只有产品参数，
        # 所以表单不拦，但人按下确认之前得知道文书上哪几格是空的）。只列字段名（数据）：
        # 原先的 `spec.advice_text()` 还接着「不填也能生成（…），填了更完整。」那半句说明，
        # 2026-09-28 铁律 12 删，措辞同 `_render_order` 的「单据里空着的：」
        advised = spec.missing_advised()
        if advised:
            lines.append("空着的：" + "、".join(f.label for f in advised))
        # 卡片上只有问题（标题）与要写进去的值（2026-09-28 铁律 12：原先那句
        # 「确认之后会生成文件，请核对以下内容：」与「合同是另一种单据：……右键……」都删了）
        confirm = ConfirmCard(f"生成{spec.title}", "", chr(10).join(lines))
        confirm.decided.connect(lambda ok, s=spec, v=values, c=card:
                                self._do_generate(s, v, ok, card=c))
        self._add(confirm)
        self._scroll_to_bottom()

    def _do_generate(self, spec, values: dict, approved: bool, *, card=None) -> None:
        from bll.store.dbapi import DbUnavailable

        card = card if card is not None else self._form_cards.get(spec.key)
        if not approved:
            if card is not None:
                card.set_result("已取消，没有生成文件。")
            return
        try:
            if spec.key == "contract" and spec.order_id is not None:
                # 合同：按单号取明细与报价，模板是客户 / 厂里的原版合同（2026-09-05 第 3 条）；
                # 2026-09-14 起有两种版式，见 _render_contract
                paths, note = self._render_contract(spec, values)
            elif spec.key == "order" and spec.order_id is not None:
                # 订单：厂里那张《锦绣前程玻璃有限责任公司订单》（2026-09-14 用户
                # 「导出订单和导出合同是两回事」）。与合同**不是一种单据**，别合并。
                paths, note = self._render_order(spec, values)
            else:
                from bll.exports_docx import render_form_docx

                labels = {f.key: f.label for f in spec.all_fields()}
                path, note = render_form_docx(
                    values, title=spec.title, template_name=spec.template, labels=labels)
                paths = [path]
        except (RuntimeError, ValueError, PermissionError) as exc:
            if card is not None:
                card.set_result(errtext.said(exc))
            return
        except DbUnavailable as exc:
            # 没登录时 _render_order / _render_contract 里的 db.connect() 抛它；
            # 它是 OSError 子类，原先落进下面那句「文件写不出去」——原因对、标签错（2026-09-15）
            if card is not None:
                card.set_result(f"打不开数据库：{errtext.said(exc)}")
            return
        except OSError as exc:
            if card is not None:
                card.set_result(f"文件写不出去：{errtext.said(exc)}")
            return
        listed = chr(10).join(str(p) for p in paths)
        if card is not None:
            card.set_result(f"已生成：{chr(10)}{listed}{chr(10)}{note}")
        from ui.widgets.chat_bubbles import NoticeLine

        for path in paths:
            self._add(NoticeLine(f"已生成{spec.title}：{path}"))
        self.notify_stage_changed()
        self._scroll_to_bottom()

    #: 表单「订单版式」的选项 → 出哪几种版式（2026-09-14 用户「必须按照那两个格式来」）。
    #: 认不得的写法（选项改过、老草稿载回来）一律**两份都出**——少出一份比多出一份糟：
    #: 人拿不到那份就得回来重出，而多出来的那份不用就是了。
    _FORMATS = {"加工承揽合同（Excel，逐片明细）": ("xlsx",),
                "大合同（Word，按配置汇总）": ("docx",),
                "两份都出": ("xlsx", "docx")}

    def _render_order(self, spec, values: dict):
        """订单（Excel）。返回 (路径列表, 说明)；缺项并进说明里（单据里空着，不编）。"""
        from bll.exports_order_xls import render_order_xlsx
        from bll.store import db

        conn = db.connect()
        try:
            path, missing, note = render_order_xlsx(conn, int(spec.order_id), values)
        finally:
            conn.close()
        if missing:
            note += "　单据里空着的：" + "；".join(missing)
        return [path], note

    def _render_contract(self, spec, values: dict):
        """合同版订单文书。返回 (路径列表, 说明)；缺项并进说明里（文书里空着，不编）。

        两种版式（2026-09-14 用户「docs 里有大合同模板和合同模板02.28，必须按照那两个格式来」）：
        - `xlsx` = 厂里的《加工承揽合同》，逐片明细，客户签字盖章回传的就是这一份；
        - `docx` = 客户那份《工程玻璃定作加工合同》（大合同），按配置汇总、带完整条款。
        取数是同一份（`exports_order.collect_order_sheet`），两份的数字不会对不上。

        **一份出不来不该把另一份也拖掉**：逐份收结果，都失败才把错误抛给调用方。
        """
        from bll.store import db

        which = self._FORMATS.get(str(values.get("doc_format") or "").strip(),
                                  ("xlsx", "docx"))
        paths: list = []
        notes: list[str] = []
        failed: list[str] = []
        conn = db.connect()
        try:
            for kind in which:
                if kind == "xlsx":
                    from bll.exports_contract_xls import render_contract_xlsx as render
                    title = "加工承揽合同"
                else:
                    from bll.exports_contract import render_contract_docx as render
                    title = "大合同"
                try:
                    path, missing, note = render(conn, int(spec.order_id), values)
                except (RuntimeError, ValueError, OSError) as exc:
                    failed.append(f"{title}没出成：{errtext.said(exc)}")
                    continue
                paths.append(path)
                if missing:
                    note += "　文书里空着的：" + "；".join(missing)
                notes.append(f"【{title}】{note}")
        finally:
            conn.close()
        if not paths:
            raise ValueError("；".join(failed) or "订单文书没有生成。")
        return paths, chr(10).join(notes + failed)
