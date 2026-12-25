"""
推播訊息的共用排版：同一份內容同時產生
  - LINE Flex Message（卡片：深色標題列、分區、紅漲綠跌、底部按鈕）
  - 純文字版（Telegram／Discord，以及 LINE 的通知預覽 altText）
用法：
  m = Msg("📈 波段策略", "10/23 進場名單・10/22 收盤資料", accent="#4f8cff", url=f"{SITE}/strategy/", button="開啟策略頁")
  m.section("出量做多", "9 檔")
  m.stock("台郡", "6269", "收 78.7", "+27.5%", up=True, sub="放量Z 104.9・5/5 日放量")
  m.kv("外資", "+120億", up=True)
  m.note("進場：收盤前半小時")
  m.text() / m.flex()
"""
from __future__ import annotations

UP, DOWN, FLAT = "#E5484D", "#16A34A", "#64748B"  # 台股慣例：紅漲綠跌
INK, MUTED, LINE_C, HEAD_BG = "#0F172A", "#64748B", "#E2E8F0", "#0B1220"


def tone(up: bool | None) -> str:
    return FLAT if up is None else UP if up else DOWN


def sign_tone(v: float | None) -> str:
    return FLAT if not v else UP if v > 0 else DOWN


def _px(p: str) -> str:
    """價格欄前面加「限價」；本身已寫市價／限價的不重複加（2026-12-25：「限價 市價」看不懂）"""
    p = str(p)
    return p if p.startswith(("市價", "限價", "收盤", "開盤")) else f"限價 {p}"


def _pxh(p: str, e) -> str:
    p = str(p)
    return f"<b>{e(p)}</b>" if p.startswith(("市價", "限價", "收盤", "開盤")) else f"限價 <b>{e(p)}</b>"


class Msg:
    def __init__(self, title: str, subtitle: str = "", accent: str = "#4f8cff", url: str | None = None, button: str = "開啟網站"):
        self.title, self.subtitle, self.accent, self.url, self.button = title, subtitle, accent, url, button
        if not (self.url or "").startswith("http"):   # 沒設 SITE_URL 時 url 會是 "/xxx/"，不附壞掉的連結
            self.url = None
        self.items: list[tuple] = []

    # ---- 內容 ----
    def section(self, title: str, badge: str = ""):
        self.items.append(("section", title, badge))
        return self

    def kv(self, label: str, value: str, color: str | None = None, up: bool | None = None):
        self.items.append(("kv", label, value, color or (tone(up) if up is not None else INK)))
        return self

    def cols(self, mid: str = "", right: str = ""):
        """股票列表的欄位標題（例如「收盤」「週轉率」）"""
        self.items.append(("cols", mid, right))
        return self

    def stock(self, name: str, code: str, mid: str = "", right: str = "", up: bool | None = None, sub: str = "", color: str | None = None, star: bool = False):
        self.items.append(("stock", name, code, mid, right, color or tone(up), sub, star))
        return self

    def plan(self, name: str, code: str, side: str, entry_time: str, entry_px: str, exit_time: str, exit_px: str, stop: str,
             score: str = "", why: str = "", color: str | None = None, star: bool = False):
        """交易計畫（2026-12-12 使用者規定的推播格式）：代號、名稱、多／空、進場時間＋進場限價、出場時間＋出場限價、停損價。
        score＝當日排序分數（例「4 分」）；why＝一行理由"""
        self.items.append(("plan", name, code, side, entry_time, entry_px, exit_time, exit_px, stop, score, why, color or INK, star))
        return self

    def line(self, text: str, color: str = INK, bold: bool = False):
        self.items.append(("line", text, color, bold))
        return self

    def note(self, text: str):
        self.items.append(("note", text))
        return self

    def empty(self) -> bool:
        return not self.items

    # ---- 純文字 ----
    def text(self) -> str:
        out = [self.title + (f"｜{self.subtitle}" if self.subtitle else "")]
        for it in self.items:
            k = it[0]
            if k == "section":
                out += ["", f"【{it[1]}】{it[2]}"]
            elif k == "kv":
                out.append(f"{it[1]}：{it[2]}")
            elif k == "cols":
                continue
            elif k == "stock":
                _, name, code, mid, right, _, sub, star = it
                head = f"{'⭐' if star else '・'}{name} {code}" + (f" {mid}" if mid else "") + (f"｜{right}" if right else "")
                out.append(head)
                if sub:
                    out += [f"   {x}" for x in sub.split("\n")]
            elif k == "plan":
                _, name, code, side, et, ep, xt, xp, sp, score, why, _, star = it
                out.append(f"{'⭐' if star else '・'}{name} {code}｜{side}" + (f"｜{score}" if score else ""))
                out.append(f"   進場 {et}｜{_px(ep)}")
                out.append(f"   出場 {xt}｜{_px(xp)}")
                out.append(f"   停損 {sp}")
                if why:
                    out.append(f"   {why}")
            elif k == "line":
                out.append(it[1])
            elif k == "note":
                out.append(f"※ {it[1]}")
        if self.url:
            out += ["", self.url]
        return "\n".join(out)

    # ---- Telegram（HTML）----
    # 顏色換成色點：紅漲綠跌、其他策略色各自一個點，方便在聊天室一眼分組
    DOT = {UP: "🔴", DOWN: "🟢", FLAT: "⚪", "#D97706": "🟠", "#7C3AED": "🟣", "#0891B2": "🔵", "#64748B": "⚪", "#F59E0B": "🟡", "#0F766E": "🟢"}

    def _tg_items(self) -> list[tuple[str, str]]:
        """每個項目轉成 (種類, HTML)。個股三行：名稱＋代號／「欄位：值」（欄位名稱來自 cols）／細節"""
        from html import escape as e
        out, cols = [], None
        for it in self.items:
            k = it[0]
            if k == "section":
                out.append(("section", f"<b>▍{e(it[1])}</b>" + (f"  <i>{e(it[2])}</i>" if it[2] else "")))
                cols = None
            elif k == "cols":
                cols = (it[1], it[2])   # 不單獨輸出，改成每檔第二行的欄位名稱
            elif k == "kv":
                out.append(("kv", f"{e(it[1])}：<b>{e(it[2])}</b>"))
            elif k == "stock":
                _, name, code, mid, right, color, sub, star = it
                dot = "⭐" if star else self.DOT.get(color, "▫️")
                head = f"{dot} <b>{e(name)}</b> <code>{e(code)}</code>"
                ml, rl = (cols or ("", ""))
                vals = []
                if mid:
                    vals.append(f"{e(ml)} {e(mid)}" if ml else e(mid))
                if right:
                    vals.append(f"{e(rl)}：<b>{e(right)}</b>" if rl else f"<b>{e(right)}</b>")
                if vals:
                    head += "\n　" + "　→　".join(vals)
                if sub:
                    head += "\n" + "\n".join(f"　<i>{e(x)}</i>" for x in sub.split("\n"))
                out.append(("stock", head))
            elif k == "plan":
                _, name, code, side, et, ep, xt, xp, sp, score, why, color, star = it
                dot = "⭐" if star else self.DOT.get(color, "▫️")
                side_t = f"🔻{side}" if side.startswith("空") else f"🔺{side}" if side.startswith("多") else side
                head = f"{dot} <b>{e(name)}</b> <code>{e(code)}</code>・<b>{e(side_t)}</b>" + (f"・{e(score)}" if score else "")
                head += f"\n　進場 {e(et)}　{_pxh(ep, e)}"
                head += f"\n　出場 {e(xt)}　{_pxh(xp, e)}"
                head += f"\n　停損 <b>{e(sp)}</b>"
                if why:
                    head += f"\n　<i>{e(why)}</i>"
                out.append(("stock", head))
            elif k == "line":
                out.append(("line", f"<b>{e(it[1])}</b>" if it[3] else e(it[1])))
            elif k == "note":
                out.append(("note", f"<blockquote expandable>{e(it[1])}</blockquote>"))
        return out

    def telegram(self, limit: int = 3800, split_sections: bool = False) -> list[str]:
        """Telegram HTML 訊息（可能多則）：只在段落／個股之間切，不會切斷標籤；續頁標題加（續）。
        split_sections＝每個段落各自一則（當沖名單：一個策略一則，比較好看），每則開頭都有標題"""
        from html import escape as e
        head = f"<b>{e(self.title)}</b>" + (f"\n<i>{e(self.subtitle)}</i>" if self.subtitle else "")
        short = f"<b>{e(self.title)}</b>" + (f"・<i>{e(self.subtitle.split('・')[0])}</i>" if self.subtitle else "")
        foot = f'\n\n<a href="{e(self.url)}">👉 {e(self.button)}</a>' if self.url else ""
        parts, cur, sec = [], [head], None
        size = lambda xs: sum(len(x) + 1 for x in xs)  # noqa: E731
        sec_seen = False   # 第一個段落跟標題同一則（不要只有標題的一則）
        for kind, h in self._tg_items():
            if kind == "section":
                sec = h
                if split_sections and sec_seen:
                    parts.append(cur)
                    cur = [short]
                elif size(cur) + len(h) + 400 > limit and len(cur) > 1:
                    parts.append(cur)
                    cur = [f"<b>{e(self.title)}</b>（續）"]
                cur.append("")   # 段落前空一行
                sec_seen = True
            elif size(cur) + len(h) > limit and len(cur) > 1:
                parts.append(cur)
                cur = [f"<b>{e(self.title)}</b>（續）"] + ([sec.replace("</b>", "（續）</b>", 1)] if sec and kind == "stock" else [])
            cur.append(h)
        parts.append(cur)
        msgs = ["\n".join(p).replace("\n\n\n", "\n\n") for p in parts if len(p) > 1 or p[0] != short]
        msgs[-1] += foot
        return msgs

    # ---- LINE Flex ----
    def flex(self) -> dict:
        body: list[dict] = []

        def sep():
            if body:
                body.append({"type": "separator", "margin": "lg", "color": LINE_C})

        for it in self.items:
            k = it[0]
            if k == "section":
                sep()
                head = [{"type": "box", "layout": "vertical", "width": "4px", "height": "14px", "backgroundColor": self.accent, "cornerRadius": "2px", "contents": []},
                        {"type": "text", "text": it[1], "weight": "bold", "size": "md", "color": INK, "flex": 1, "margin": "sm"}]
                if it[2]:
                    head.append({"type": "text", "text": it[2], "size": "xs", "color": MUTED, "align": "end", "flex": 0})
                body.append({"type": "box", "layout": "horizontal", "alignItems": "center", "margin": "lg", "contents": head})
            elif k == "kv" and len(it[2]) > 20:  # 長清單：標題一行、內容一行
                body.append({"type": "box", "layout": "vertical", "margin": "md", "contents": [
                    {"type": "text", "text": it[1], "size": "xs", "color": MUTED},
                    {"type": "text", "text": it[2], "size": "sm", "color": it[3], "wrap": True, "margin": "xs"}]})
            elif k == "kv":
                body.append({"type": "box", "layout": "horizontal", "margin": "sm", "contents": [
                    {"type": "text", "text": it[1], "size": "sm", "color": MUTED, "flex": 5, "wrap": True},
                    {"type": "text", "text": it[2], "size": "sm", "color": it[3], "weight": "bold", "align": "end", "flex": 5, "wrap": True}]})
            elif k == "cols":
                body.append({"type": "box", "layout": "horizontal", "margin": "md", "contents": [
                    {"type": "text", "text": " ", "size": "xxs", "flex": 5},
                    {"type": "text", "text": it[1] or " ", "size": "xxs", "color": MUTED, "align": "end", "flex": 3},
                    {"type": "text", "text": it[2] or " ", "size": "xxs", "color": MUTED, "align": "end", "flex": 3}]})
            elif k == "stock":
                _, name, code, mid, right, color, sub, star = it
                left = [{"type": "span", "text": ("★ " if star else "") + name, "weight": "bold", "color": "#F59E0B" if star else INK},
                        {"type": "span", "text": f"  {code}", "size": "xs", "color": MUTED}]
                row = [{"type": "text", "contents": left, "size": "sm", "flex": 5, "wrap": True}]
                if mid:
                    row.append({"type": "text", "text": mid, "size": "xs", "color": MUTED, "align": "end", "flex": 3, "gravity": "center"})
                if right:
                    row.append({"type": "text", "text": right, "size": "sm", "color": color, "weight": "bold", "align": "end", "flex": 3, "gravity": "center"})
                box = {"type": "box", "layout": "vertical", "margin": "md", "contents": [{"type": "box", "layout": "horizontal", "contents": row}]}
                if sub:
                    box["contents"].append({"type": "text", "text": sub, "size": "xs", "color": MUTED, "wrap": True, "margin": "xs"})
                body.append(box)
            elif k == "plan":
                _, name, code, side, et, ep, xt, xp, sp, score, why, color, star = it
                left = [{"type": "span", "text": ("★ " if star else "") + name, "weight": "bold", "color": "#F59E0B" if star else INK},
                        {"type": "span", "text": f"  {code}", "size": "xs", "color": MUTED}]
                row = [{"type": "text", "contents": left, "size": "sm", "flex": 5, "wrap": True},
                       {"type": "text", "text": side + (f"・{score}" if score else ""), "size": "sm", "color": color, "weight": "bold", "align": "end", "flex": 4}]
                lines = [f"進場 {et}｜{_px(ep)}", f"出場 {xt}｜{_px(xp)}", f"停損 {sp}"] + ([why] if why else [])
                body.append({"type": "box", "layout": "vertical", "margin": "md", "contents": [
                    {"type": "box", "layout": "horizontal", "contents": row},
                    *[{"type": "text", "text": x, "size": "xs", "color": MUTED, "wrap": True, "margin": "xs"} for x in lines]]})
            elif k == "line":
                body.append({"type": "text", "text": it[1], "size": "sm", "color": it[2], "wrap": True, "margin": "sm", **({"weight": "bold"} if it[3] else {})})
            elif k == "note":
                body.append({"type": "text", "text": it[1], "size": "xxs", "color": MUTED, "wrap": True, "margin": "md"})

        bubble = {
            "type": "bubble", "size": "mega",
            "header": {"type": "box", "layout": "vertical", "backgroundColor": HEAD_BG, "paddingAll": "16px", "contents": [
                {"type": "box", "layout": "vertical", "height": "3px", "width": "36px", "backgroundColor": self.accent, "cornerRadius": "2px", "contents": []},
                {"type": "text", "text": self.title, "color": "#FFFFFF", "weight": "bold", "size": "lg", "wrap": True, "margin": "md"},
                *([{"type": "text", "text": self.subtitle, "color": "#94A3B8", "size": "xs", "wrap": True, "margin": "xs"}] if self.subtitle else []),
            ]},
            "body": {"type": "box", "layout": "vertical", "paddingAll": "16px", "paddingTop": "4px", "contents": body or [{"type": "text", "text": "—", "color": MUTED}]},
        }
        if self.url:
            bubble["footer"] = {"type": "box", "layout": "vertical", "paddingAll": "12px", "contents": [
                {"type": "button", "style": "primary", "height": "sm", "color": self.accent, "action": {"type": "uri", "label": self.button[:20], "uri": self.url}}]}
        alt = (self.title + (f"｜{self.subtitle}" if self.subtitle else ""))[:390]
        return {"type": "flex", "altText": alt, "contents": bubble}
