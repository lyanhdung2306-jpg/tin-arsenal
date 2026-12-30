"""Tạo trang tin Arsenal (site/index.html). Chỉ dùng thư viện chuẩn của Python."""
import html, json, pathlib, re, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

VN = timezone(timedelta(hours=7))
FEEDS = {
    "VnExpress": "https://vnexpress.net/rss/the-thao.rss",
    "Tuổi Trẻ": "https://tuoitre.vn/rss/the-thao.rss",
    "Thanh Niên": "https://thanhnien.vn/rss/the-thao.rss",
    "VietnamNet": "https://vietnamnet.vn/rss/the-thao.rss",
    "Dân Trí": "https://dantri.com.vn/rss/the-thao.rss",
    "24h": "https://cdn.24h.com.vn/upload/rss/bongda.rss",
}
# Báo nước ngoài: chỉ dùng cho bài nhận định trước trận (tiếng Anh).
PV_FEEDS = {
    "Sports Mole": "https://www.sportsmole.co.uk/rss.xml",
    "The Guardian": "https://www.theguardian.com/football/arsenal/rss",
}
PV_EN = re.compile(r"\b(preview|predict\w*|team news|line-?ups?)\b", re.I)
ARSENAL = re.compile(r"\b(arsenal|pháo thủ|arteta)\b", re.I)
CHAMPIONS = re.compile(r"\b(champions league|cúp c1|c1 châu âu)\b", re.I)
BETTING = re.compile(r"(soi kèo|tỷ lệ kèo|tỷ lệ cược|nhà cái|cá cược)", re.I)
TRANSFER = re.compile(r"\b(chuyển nhượng|chiêu mộ|gia hạn|hợp đồng|cho mượn|gia nhập|đàm phán|hỏi mua|mua|bán(?! kết)|tân binh)\b", re.I)
PREVIEW = re.compile(r"\b(nhận định|dự đoán|phân tích|đội hình|chấm điểm|trước trận|đại chiến|lịch thi đấu)\b", re.I)
STOP = set("arsenal pháo thủ arteta của và là có không được cho với trong một những các khi đã sẽ đến từ về tại sau trước ngoại hạng anh champions league đội bóng trận đấu hlv".split())
LEAGUES = {"eng.1": "Ngoại hạng Anh", "uefa.champions": "Champions League",
           "eng.fa": "FA Cup", "eng.league_cup": "League Cup"}

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (arsenal-news)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()

def clean(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()

def image_of(item):
    """Lấy ảnh lớn nhất mà nguồn tin đính kèm trong RSS."""
    best, width = "", -1
    for el in item:
        tag = el.tag.rsplit("}", 1)[-1]
        url = el.get("url", "")
        kind = el.get("type", "") + el.get("medium", "")
        if tag not in ("content", "thumbnail", "enclosure") or not url.startswith("http"):
            continue
        if "video" in kind or "audio" in kind:
            continue
        w = int(el.get("width") or 0) if (el.get("width") or "0").isdigit() else 0
        if w > width:
            best, width = url, w
    if not best:
        # Một số báo dùng nháy đơn hoặc data-src / data-original.
        desc = item.findtext("description") or ""
        for attr in ("data-original", "data-src", "src"):
            m = re.search(r"""<img[^>]*?\s%s\s*=\s*["']?((?:https?:)?//[^"'\s>]+)""" % attr, desc, re.I)
            if m:
                best = html.unescape(m.group(1))
                break
        if best.startswith("//"):
            best = "https:" + best
    return best

def og_image(page):
    """Ảnh đại diện của bài viết (thẻ og:image)."""
    for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
        if re.search(r"""(property|name)\s*=\s*["'](og:image|twitter:image)["']""", tag, re.I):
            m = re.search(r"""content\s*=\s*["'](https?://[^"']+)["']""", tag, re.I)
            if m:
                return html.unescape(m.group(1))
    return ""

def add_missing_images(items):
    for it in items:
        if not it["image"]:
            try:
                it["image"] = og_image(get(it["link"]).decode("utf-8", "ignore"))
            except Exception as ex:
                print("ảnh", it["link"], ex)

def parse_feed(data, source):
    out = []
    for it in ET.fromstring(data).iter("item"):
        title, link = clean(it.findtext("title")), (it.findtext("link") or "").strip()
        if not title or not link.startswith("http"):
            continue
        try:
            when = parsedate_to_datetime(it.findtext("pubDate").replace("GMT+7", "+0700"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        summary = clean(it.findtext("description"))
        if len(summary) > 160:
            summary = summary[:160].rsplit(" ", 1)[0] + "…"
        out.append(dict(title=title, link=link, when=when, summary=summary, source=source,
                        image=image_of(it)))
    return out

def words(title):
    return {w for w in re.findall(r"[^\W\d_]{2,}", title.lower()) if w not in STOP}

def group(items):
    """Gộp các bài cùng một chuyện; chuyện được nhiều nguồn đưa sẽ đứng trước."""
    groups = []
    for it in sorted(items, key=lambda x: x["when"], reverse=True):
        w = words(it["title"])
        for g in groups:
            if len(w & g["words"]) >= 5:
                g["sources"].add(it["source"])
                break
        else:
            groups.append(dict(item=it, words=w, sources={it["source"]}))
    groups.sort(key=lambda g: (len(g["sources"]), g["item"]["when"]), reverse=True)
    return groups

def teams_of(event):
    """Trả về [(tên, logo)] theo thứ tự đội nhà, đội khách."""
    try:
        comps = sorted(event["competitions"][0]["competitors"], key=lambda c: c["homeAway"] != "home")
        out = []
        for c in comps:
            t = c["team"]
            logos = t.get("logos") or []
            logo = logos[0]["href"] if logos else f"https://a.espncdn.com/i/teamlogos/soccer/500/{t['id']}.png"
            out.append((t["displayName"], logo))
        if len(out) == 2:
            return out
    except (KeyError, IndexError, TypeError):
        pass
    # Thiếu dữ liệu: chỉ hiện tên. ESPN ghi "Đội khách at Đội nhà".
    return [(n, "") for n in reversed(event["name"].split(" at ", 1))]

def match_html(teams):
    return " – ".join(
        (f'<img src="{html.escape(logo)}" alt="" width="24" height="24" '
         'style="vertical-align:middle;object-fit:contain;margin-right:4px">' if logo else "")
        + html.escape(name)
        for name, logo in teams)

def parse_fixtures(data, comp, now):
    out = []
    for e in json.loads(data).get("events", []):
        when = datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
        if when > now:
            out.append((when, teams_of(e), comp))
    return out

def news_html(groups):
    if not groups:
        return "<p>Chưa có tin.</p>"
    e = html.escape
    cards = []
    for g in groups[:15]:
        it = g["item"]
        image = (f'<a href="{e(it["link"])}"><img src="{e(it["image"])}" alt="" loading="lazy" '
                 'referrerpolicy="no-referrer" onerror="this.remove()"></a>') if it["image"] else ""
        cards.append(
            f'<article>{image}<h3><a href="{e(it["link"])}">{e(it["title"])}</a></h3>'
            f'<p>{e(it["summary"])}</p><small>{e(", ".join(sorted(g["sources"])))} · '
            f'{it["when"].astimezone(VN):%d/%m %H:%M}</small></article>')
    return "".join(cards)

def foreign_previews(items, now):
    seen, out = set(), []
    for i in sorted(items, key=lambda x: x["when"], reverse=True):
        t = i["title"]
        if (i["link"] not in seen and now - i["when"] < timedelta(days=10)
                and re.search(r"\barsenal\b", t, re.I) and PV_EN.search(t)
                and not re.search(r"\b(women|wsl|u21|under-21)\b", t + i["link"], re.I)):
            seen.add(i["link"])
            out.append(i)
    return out[:8]

def render(items, fixtures, errors, now, cl_items=(), foreign=()):
    recent = [i for i in items if now - i["when"] < timedelta(days=7)]
    is_tr = lambda i: bool(TRANSFER.search(i["title"]))
    matches = "".join(
        f"<article><b>{w.astimezone(VN):%d/%m · %H:%M}</b> <br>{match_html(n)}<br><small>{c}</small></article>"
        for w, n, c in sorted(fixtures)[:8]) or "<p>Chưa lấy được lịch.</p>"
    warn = f"<p><small>Không tải được: {html.escape(', '.join(errors))}</small></p>" if errors else ""
    is_pv = lambda i: bool(PREVIEW.search(i["title"]))
    previews = [i for i in recent if is_pv(i)]
    others = [i for i in recent if not is_pv(i)]
    cl = [i for i in cl_items if now - i["when"] < timedelta(days=7)]
    foreign_html = ("<h2>Báo nước ngoài (tiếng Anh)</h2>" +
                    news_html([dict(item=i, sources={i["source"]}) for i in foreign])) if foreign else ""
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Tin Arsenal</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:auto;padding:16px}}
h1,h2{{color:#db0007}}article{{border-bottom:1px solid #8884;padding:10px 0}}a{{color:inherit;font-weight:600}}
p{{margin:4px 0}}body{{min-height:100vh;touch-action:pan-y pinch-zoom}}nav{{position:sticky;top:0;z-index:10;display:flex;gap:6px;padding:8px 0;background:Canvas}}
nav button{{flex:1;padding:8px 4px;border:1px solid #db0007;border-radius:8px;background:none;color:inherit;font:600 13px system-ui}}
nav button.on{{background:#db0007;color:#fff}}h3{{font-size:18px;line-height:1.35;margin:8px 0 4px}}
article>a>img{{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:8px}}small{{opacity:.7}}:root{{color-scheme:light dark}}</style>
<h1>Tin Arsenal</h1><small>Cập nhật {now.astimezone(VN):%d/%m/%Y %H:%M} (giờ Việt Nam)</small>{warn}
<nav><button data-t="lich">Lịch &amp; Nhận định</button><button data-t="tin">Tin &amp; Chuyển nhượng</button><button data-t="c1">Champions League</button></nav>
<section id="lich"><h2>Lịch thi đấu</h2>{matches}<h2>Nhận định</h2>{news_html(group(previews)) if previews or not foreign else ""}{foreign_html}</section>
<section id="tin"><p><a href="https://baomoi.com/arsenal-t31093014.epi">Xem thêm tin Arsenal trên Báo Mới →</a></p><h2>Chuyển nhượng</h2>{news_html(group([i for i in others if is_tr(i)]))}<h2>Tin tức</h2>{news_html(group([i for i in others if not is_tr(i)]))}</section>
<section id="c1"><h2>Champions League</h2>{news_html(group(cl))}</section>
<script>
const tabs=document.querySelectorAll("nav button");
function show(id){{
  if(!document.getElementById(id))id="lich";
  document.querySelectorAll("section").forEach(x=>x.hidden=x.id!==id);
  tabs.forEach(x=>x.className=x.dataset.t===id?"on":"");
}}
tabs.forEach(x=>x.onclick=()=>{{history.replaceState(null,"","#"+x.dataset.t);show(x.dataset.t);scrollTo(0,0)}});
show(location.hash.slice(1));
// Vuốt ngang để chuyển tab. Bỏ qua mép màn hình vì Safari dùng để quay lại.
let x0=null,y0=0;
addEventListener("touchstart",e=>{{
  const t=e.touches[0];
  x0=e.touches.length===1&&t.clientX>24&&t.clientX<innerWidth-24?t.clientX:null;
  y0=t.clientY;
}},{{passive:true}});
addEventListener("touchend",e=>{{
  if(x0===null)return;
  const t=e.changedTouches[0],dx=t.clientX-x0,dy=t.clientY-y0;
  x0=null;
  if(Math.abs(dx)<60||Math.abs(dx)<Math.abs(dy)*1.5)return;
  const list=[...tabs],i=list.findIndex(b=>b.className==="on"),next=list[i+(dx<0?1:-1)];
  if(next)next.click();
}},{{passive:true}});
</script></html>"""

def main():
    now, items, fixtures, errors = datetime.now(timezone.utc), [], [], []
    for name, url in FEEDS.items():
        try:
            items += parse_feed(get(url), name)
        except Exception as ex:
            errors.append(name); print(name, ex)
    # Báo trong nước chỉ có mục thể thao chung: bỏ bài cá cược rồi lọc theo từ khóa.
    text = lambda i: i["title"] + " " + i["summary"]
    items = [i for i in items if not BETTING.search(text(i))]
    cl_items = [i for i in items if CHAMPIONS.search(text(i))]
    items = [i for i in items if ARSENAL.search(text(i))]
    add_missing_images([i for i in {i["link"]: i for i in items + cl_items}.values()
                        if now - i["when"] < timedelta(days=7)])
    pv = []
    for name, url in PV_FEEDS.items():
        try:
            pv += parse_feed(get(url), name)
        except Exception as ex:
            errors.append(name); print(name, ex)
    foreign = foreign_previews(pv, now)
    add_missing_images(foreign)
    for code, comp in LEAGUES.items():
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/teams/359/schedule?fixture=true"
        try:
            fixtures += parse_fixtures(get(url), comp, now)
        except Exception as ex:
            errors.append("lịch " + comp); print(comp, ex)
    if not items and not fixtures:
        raise SystemExit("Không tải được nguồn nào, giữ nguyên trang cũ.")
    pathlib.Path("site").mkdir(exist_ok=True)
    pathlib.Path("site/index.html").write_text(render(items, fixtures, errors, now, cl_items, foreign), encoding="utf-8")

if __name__ == "__main__":
    main()
