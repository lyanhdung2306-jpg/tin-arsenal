"""Tạo trang tin Arsenal (site/index.html). Chỉ dùng thư viện chuẩn của Python."""
import html, json, os, pathlib, re, unicodedata, urllib.parse, urllib.request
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
    """Gộp các bài cùng một chuyện; bài mới nhất đứng trước."""
    groups = []
    for it in sorted(items, key=lambda x: x["when"], reverse=True):
        w = words(it["title"])
        for g in groups:
            if len(w & g["words"]) >= 5:
                g["sources"].add(it["source"])
                break
        else:
            groups.append(dict(item=it, words=w, sources={it["source"]}))
    groups.sort(key=lambda g: g["item"]["when"], reverse=True)  # mới nhất đứng trước
    return groups

def teams_of(event):
    """Trả về [(tên, logo)] theo thứ tự đội nhà, đội khách."""
    try:
        comps = sorted(event["competitions"][0]["competitors"], key=lambda c: c["homeAway"] != "home")
        out = []
        for c in comps:
            t = c["team"]
            logos = t.get("logos") or ([{"href": t["logo"]}] if t.get("logo") else [])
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

# ---------- Video highlight (YouTube Data API) ----------
# (tên giải, mã ESPN, tham số tìm kênh, tên kênh)
VIDEO_LEAGUES = [
    ("Ngoại hạng Anh", "eng.1", {"forHandle": "@FPTBongDaOfficial"}, "FPT Bóng Đá"),
    ("La Liga", "esp.1", {"forHandle": "@LaLiga"}, "LALIGA"),
    ("Bundesliga", "ger.1", {"id": "UC6UL29enLNe4mqwTfAyeNuw"}, "Bundesliga"),
]
# Cách gọi khác của đội trong tiêu đề video (đã bỏ dấu, viết thường).
ALIASES = {
    "manchester city": ["man city"], "manchester united": ["man utd", "man united"],
    "tottenham hotspur": ["tottenham", "spurs"], "newcastle united": ["newcastle"],
    "brighton hove albion": ["brighton"], "nottingham forest": ["nottingham", "forest"],
    "afc bournemouth": ["bournemouth"], "leeds united": ["leeds"], "coventry city": ["coventry"],
    "ipswich town": ["ipswich"], "hull city": ["hull"],
    "atletico madrid": ["atletico", "atleti"], "athletic club": ["athletic bilbao", "athletic"],
    "real betis": ["betis"], "celta vigo": ["celta"],
    "bayern munich": ["bayern"], "borussia dortmund": ["dortmund", "bvb"],
    "bayer leverkusen": ["leverkusen"], "rb leipzig": ["leipzig"], "eintracht frankfurt": ["frankfurt"],
    "vfb stuttgart": ["stuttgart"], "borussia monchengladbach": ["gladbach", "monchengladbach"],
    "paris saint germain": ["psg", "paris sg"], "as monaco": ["monaco"],
    "olympique marseille": ["marseille"], "marseille": ["marseille"], "lyon": ["olympique lyonnais"],
    "lille": ["losc"], "stade rennais": ["rennes"],
}
BIG_SIX = ["Arsenal", "Chelsea", "Liverpool", "Manchester City", "Manchester United", "Tottenham Hotspur"]
HIGHLIGHT = re.compile(r"highlight|resum|zusammenfassung", re.I)
NOT_WANTED = re.compile(r"\b(women|nu|femenin\w*|feminin\w*|frauen|u1[789]|u2[013]|youth|efootball|fc ?2[67]|simulation)\b|#shorts", re.I)
OTHER_CUPS = re.compile(r"champions league|europa|conference league|fa cup|carabao|cup c[123]", re.I)

def plain(text):
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", text))

def names_of(team):
    name = plain(team)
    short = " ".join(w for w in name.split() if w not in ("fc", "cf", "afc", "sc"))
    return {name, short, *ALIASES.get(name, []), *ALIASES.get(short, [])} - {""}

def mentions(title, team):
    t = f" {plain(title)} "
    return any(f" {n} " in t for n in names_of(team))

TABLE_LEAGUES = [("Ngoại hạng Anh", "eng.1"), ("La Liga", "esp.1"), ("Bundesliga", "ger.1"), ("Ligue 1", "fra.1")]

def table_rows(code):
    """Bảng xếp hạng của một giải, đội đầu bảng đứng trước."""
    data = json.loads(get(f"https://site.api.espn.com/apis/v2/sports/soccer/{code}/standings"))
    rows = []
    for e in data["children"][0]["standings"]["entries"]:
        stats = {x["name"]: x.get("value") for x in e["stats"] if "name" in x}
        logos = e["team"].get("logos") or [{}]
        rows.append(dict(
            rank=int(stats["rank"]), id=e["team"].get("id", ""), team=e["team"]["displayName"], logo=logos[0].get("href", ""),
            **{k: int(stats.get(n) or 0) for k, n in (
                ("played", "gamesPlayed"), ("won", "wins"), ("drawn", "ties"), ("lost", "losses"),
                ("diff", "pointDifferential"), ("points", "points"))}))
    return sorted(rows, key=lambda r: r["rank"])

def standings(code):
    return [r["team"] for r in table_rows(code)]

def collect_c1(errors):
    try:
        return table_rows("uefa.champions")
    except Exception as ex:
        errors.append("bảng xếp hạng C1"); print("bxh c1", ex)
        return []

def parse_c1_matches(data, now):
    """Các trận C1 chưa đá trong lịch của một đội: {(giờ, tên trận): (giờ, hai đội)}."""
    out = {}
    for event in json.loads(data).get("events", []):
        when = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
        if when > now:
            out[(when, event["name"])] = (when, teams_of(event))
    return out

def collect_c1_matches(table, now, errors):
    """Gộp lịch của cả 36 đội (cùng địa chỉ đang dùng cho lịch Arsenal), bỏ trận trùng."""
    found, failed = {}, 0
    for row in table:
        url = ("https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.champions/"
               f"teams/{row['id']}/schedule?fixture=true")
        try:
            found.update(parse_c1_matches(get(url), now))
        except Exception as ex:
            failed += 1; print("lịch c1", row["team"], ex)
    if failed or not table:
        errors.append("lịch C1" + (f" ({failed} đội)" if failed else ""))
    return sorted(found.values(), key=lambda m: m[0])[:36]  # đủ hai lượt trận

def c1_matches_html(matches):
    out, day = [], ""
    for when, teams in matches:
        local = when.astimezone(VN)
        if f"{local:%d/%m}" != day:
            day = f"{local:%d/%m}"
            out.append(f"<h3>Ngày {day}</h3>")
        css = ' class="me"' if any(name == "Arsenal" for name, _ in teams) else ""
        out.append(f"<article{css}><b>{local:%H:%M}</b><br>{match_html(teams)}</article>")
    return "".join(out) or "<p>Chưa lấy được lịch thi đấu.</p>"

def collect_tables(errors):
    out = []
    for league, code in TABLE_LEAGUES:
        try:
            rows = table_rows(code)
        except Exception as ex:
            rows = []; errors.append("bảng xếp hạng " + league); print("bxh", league, ex)
        out.append(dict(league=league, rows=rows))
    return out

# ---------- Kết quả 5 trận gần nhất của Big 6 ----------
RESULT_LEAGUES = dict(LEAGUES, **{"uefa.europa": "Europa League", "uefa.europa.conf": "Conference League"})

def score_of(competitor):
    score = competitor.get("score")
    if isinstance(score, dict):
        score = score.get("displayValue", score.get("value"))
    text = str(int(score)) if isinstance(score, float) else str(score)
    if competitor.get("shootoutScore") is not None:
        text += f" ({int(float(competitor['shootoutScore']))})"  # luân lưu
    return text

def parse_results(data, comp, team_id):
    out = []
    for event in json.loads(data).get("events", []):
        try:
            match = event["competitions"][0]
            status = match.get("status") or event.get("status")
            if not status["type"]["completed"]:
                continue
            home, away = sorted(match["competitors"], key=lambda c: c["homeAway"] != "home")
            me, other = (home, away) if str(home["team"]["id"]) == str(team_id) else (away, home)
            mark = "T" if me.get("winner") else "B" if other.get("winner") else "H"
            out.append(dict(
                when=datetime.fromisoformat(event["date"].replace("Z", "+00:00")), comp=comp, mark=mark,
                home=home["team"]["displayName"], away=away["team"]["displayName"],
                score=f"{score_of(home)} – {score_of(away)}"))
        except (KeyError, IndexError, TypeError, ValueError) as ex:
            print("kết quả", comp, ex)
    return out

def collect_results(errors):
    try:
        ids = {r["team"]: r["id"] for r in table_rows("eng.1")}
    except Exception as ex:
        errors.append("kết quả Big 6"); print("kết quả", ex)
        return []
    out = []
    for team in BIG_SIX:
        matches = []
        for code, comp in RESULT_LEAGUES.items():
            try:
                url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/teams/{ids[team]}/schedule"
                matches += parse_results(get(url), comp, ids[team])
            except Exception as ex:
                print("kết quả", team, comp, ex)
                if code == "eng.1":
                    errors.append("kết quả " + team)
        matches.sort(key=lambda m: m["when"], reverse=True)
        out.append(dict(team=team, matches=matches[:5]))
    return out

def results_html(results):
    e, out = html.escape, []
    for r in results:
        badges = "".join(f'<i class="{m["mark"]}">{m["mark"]}</i>' for m in r["matches"])
        rows = "".join(
            f'<article><small>{m["when"].astimezone(VN):%d/%m} · {e(m["comp"])}</small><br>'
            f'{e(m["home"])} <b>{e(m["score"])}</b> {e(m["away"])}</article>'
            for m in r["matches"]) or "<p>Chưa lấy được kết quả.</p>"
        out.append(f'<details{" open" if r["team"] == "Arsenal" else ""}><summary>{e(r["team"])} {badges}</summary>{rows}</details>')
    return ("<h2>5 trận gần nhất</h2><p><small>T thắng · H hòa · B thua, trận mới nhất đứng trước. "
            "Bấm tên đội để xem.</small></p>" + "".join(out)) if out else "<p>Chưa lấy được kết quả.</p>"

def sub_tabs(section, names):
    buttons = "".join(f'<button data-s="{section}" data-l="{n}">{html.escape(x)}</button>' for n, x in enumerate(names))
    return f'<div class="sub">{buttons}</div>'

def table_html(rows, zones=False):
    if not rows:
        return "<p>Chưa lấy được bảng xếp hạng.</p>"
    e, body = html.escape, ""
    for r in rows:
        css = ["me"] if r["team"] == "Arsenal" else []
        if zones:  # Vòng phân hạng C1: 1–8 đi thẳng, 9–24 đá play-off, 25–36 bị loại.
            css.append("z1" if r["rank"] <= 8 else "z2" if r["rank"] <= 24 else "z3")
        logo = f'<img src="{e(r["logo"])}" alt="" width="20" height="20">' if r["logo"] else ""
        body += (f'<tr class="{" ".join(css)}"><td>{r["rank"]}</td><td class="team">{logo}{e(r["team"])}</td>'
                 f'<td>{r["played"]}</td><td>{r["won"]}</td><td>{r["drawn"]}</td><td>{r["lost"]}</td>'
                 f'<td>{r["diff"]:+d}</td><td><b>{r["points"]}</b></td></tr>')
    return ('<table><tr><th>#</th><th class="team">Đội</th><th>Tr</th><th>T</th><th>H</th><th>B</th>'
            f'<th>HS</th><th>Đ</th></tr>{body}</table>')

def tables_html(tables):
    out = [sub_tabs("bxh", [t["league"] for t in tables])]
    for n, t in enumerate(tables):
        out.append(f'<div class="league" data-s="bxh" data-l="{n}"><h2>{html.escape(t["league"])}</h2>'
                   f'{table_html(t["rows"])}</div>')
    return "".join(out)

def seconds(duration):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    return sum(int(v or 0) * k for v, k in zip(m.groups(), (3600, 60, 1))) if m else 0

def youtube(endpoint, key, **params):
    query = urllib.parse.urlencode(dict(params, key=key))
    return json.loads(get(f"https://www.googleapis.com/youtube/v3/{endpoint}?{query}"))

def playable_in_vietnam(video):
    limit = video["contentDetails"].get("regionRestriction", {})
    if "VN" in limit.get("blocked", []) or ("allowed" in limit and "VN" not in limit["allowed"]):
        return False
    return video["status"].get("embeddable", False)

def verdict(video, table, mixed, targets):
    """Trả về "ok" hoặc lý do video bị loại."""
    title = video["snippet"]["title"]
    if not HIGHLIGHT.search(title) or NOT_WANTED.search(plain(title)) or "#shorts" in title.lower():
        return "other"
    if not 60 <= seconds(video["contentDetails"].get("duration")) <= 25 * 60:
        return "other"
    if not any(mentions(title, t) for t in targets):
        return "team"
    # Kênh đăng nhiều giải: đòi đủ 2 đội cùng giải để không lẫn cúp châu Âu.
    if mixed and (OTHER_CUPS.search(title) or sum(mentions(title, t) for t in table) < 2):
        return "team"
    return "ok" if playable_in_vietnam(video) else "blocked"

def league_videos(key, table, channel, mixed, now, stats, targets):
    info = youtube("channels", key, part="contentDetails", **channel)
    playlist = info["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    season = datetime(now.year if now.month >= 8 else now.year - 1, 8, 1, tzinfo=timezone.utc)
    found, page = [], ""
    for _ in range(20):  # tối đa 1000 video mới nhất của kênh
        batch = youtube("playlistItems", key, part="contentDetails", playlistId=playlist,
                        maxResults=50, **({"pageToken": page} if page else {}))
        ids = ",".join(i["contentDetails"]["videoId"] for i in batch.get("items", []))
        if not ids:
            break
        videos = youtube("videos", key, part="snippet,contentDetails,status", id=ids)["items"]
        dated = [(datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00")), v)
                 for v in videos]
        for w, v in dated:
            if w < season:
                continue
            result = verdict(v, table, mixed, targets)
            stats["scanned"] = stats.get("scanned", 0) + 1
            stats[result] = stats.get(result, 0) + 1
            if result == "ok":
                found.append(dict(id=v["id"], title=v["snippet"]["title"], when=w))
            elif result != "other":
                print(result, v["snippet"]["title"])
            stats["oldest"] = min(w, stats.get("oldest", w))
        page = batch.get("nextPageToken", "")
        if len(found) >= 8 or not page or any(w < season for w, _ in dated):
            break
    return sorted(found, key=lambda v: v["when"], reverse=True)[:8]

def collect_videos(now, errors):
    key = os.environ.get("YT_API_KEY", "").strip()
    if not key:
        return []
    out = []
    for league, code, channel, source in VIDEO_LEAGUES:
        entry = dict(league=league, source=source, top=[], items=[], stats={})
        try:
            table = standings(code)
            english = code == "eng.1"
            entry["group"] = "Big 6" if english else "Top 5"
            entry["top"] = BIG_SIX if english else table[:5]
            entry["items"] = league_videos(key, table, channel, english, now, entry["stats"], entry["top"])
        except Exception as ex:
            errors.append("video " + league); print("video", league, ex)
        out.append(entry)
    return out

def videos_html(videos):
    if not videos:
        return "<p>Chưa cài khóa YouTube (YT_API_KEY) nên chưa có video.</p>"
    e = html.escape
    out = [sub_tabs("video", [v["league"] for v in videos])]
    for n, v in enumerate(videos):
        out.append(f'<div class="league" data-s="video" data-l="{n}">')
        out.append(f'<h2>{e(v["league"])}</h2><p><small>{v.get("group", "Top 5")}: {e(", ".join(v["top"]) or "chưa lấy được")}'
                   f' · Nguồn: {e(v["source"])}</small></p>')
        for i in v["items"]:
            out.append(
                f'<article><div class="player" data-id="{e(i["id"])}"><button class="play" aria-label="Phát video">'
                f'<img src="https://i.ytimg.com/vi/{e(i["id"])}/hqdefault.jpg" alt="" loading="lazy"><span>▶</span>'
                f'</button></div><h3>{e(i["title"])}</h3><small>{i["when"].astimezone(VN):%d/%m %H:%M}</small></article>')
        if len(v["items"]) < 6:
            out.append(f'<p><small>Hiện chỉ tìm được {len(v["items"])} video phát được tại Việt Nam.</small></p>')
            st = v.get("stats") or {}
            if st.get("scanned"):
                out.append(f'<p><small>Đã quét {st["scanned"]} video từ {st["oldest"].astimezone(VN):%d/%m}: '
                           f'{st.get("other", 0)} không phải highlight, {st.get("team", 0)} highlight không khớp nhóm đội, '
                           f'{st.get("blocked", 0)} bị chặn tại Việt Nam hoặc cấm nhúng.</small></p>')
        out.append("</div>")
    return "".join(out)

# ---------- Tin và chuyển nhượng theo từng đội Big 6 ----------
TEAM_NEWS = {
    "Arsenal": ARSENAL,
    "Chelsea": re.compile(r"\bchelsea\b", re.I),
    "Liverpool": re.compile(r"\bliverpool\b", re.I),
    "Manchester City": re.compile(r"\b(man city|manchester city|man xanh)\b", re.I),
    # "MU" chỉ nhận chữ hoa để không lẫn với từ khác.
    "Manchester United": re.compile(r"\b((?i:man utd|man united|manchester united|quỷ đỏ thành manchester)|MU|M\.U)\b"),
    "Tottenham Hotspur": re.compile(r"\b(tottenham|spurs)\b", re.I),
}

def teams_in(item):
    """Đội được nhắc ở tiêu đề; nếu tiêu đề không có thì mới xét đoạn trích."""
    for text in (item["title"], item["summary"]):
        found = [team for team, pattern in TEAM_NEWS.items() if pattern.search(text)]
        if found:
            return found
    return []

def by_team_html(items):
    out = []
    for team in TEAM_NEWS:
        groups = group([i for i in items if team in teams_in(i)])
        opened = " open" if team == "Arsenal" else ""
        out.append(f'<details{opened}><summary>{html.escape(team)} <small>({min(len(groups), 15)})</small></summary>'
                   f'{news_html(groups)}</details>')
    return "".join(out)

OTHER_NEWS = {
    "La Liga": re.compile(r"\b(la liga|real madrid|barcelona|barca|atletico|atlético)\b", re.I),
    "Bundesliga": re.compile(r"\b(bundesliga|bayern|dortmund|leverkusen|leipzig)\b", re.I),
    "Ligue 1": re.compile(r"\b(ligue 1|psg|paris saint.germain|marseille|monaco|lyon)\b", re.I),
}

def in_league(item, pattern):
    return bool(pattern.search(item["title"] + " " + item["summary"]))

def other_leagues_html(items):
    out = []
    for n, (league, pattern) in enumerate(OTHER_NEWS.items()):
        groups = group([i for i in items if in_league(i, pattern)])
        opened = " open" if n == 0 else ""
        out.append(f'<details{opened}><summary>{league} <small>({min(len(groups), 15)})</small></summary>'
                   f'{news_html(groups)}</details>')
    return "".join(out)

def render(items, fixtures, errors, now, c1_matches=(), foreign=(), videos=(), tables=(), results=(), c1=(), team_items=(), other_items=()):
    recent = [i for i in items if now - i["when"] < timedelta(days=7)]
    is_tr = lambda i: bool(TRANSFER.search(i["title"]))
    matches = "".join(
        f"<article><b>{w.astimezone(VN):%d/%m · %H:%M}</b> <br>{match_html(n)}<br><small>{c}</small></article>"
        for w, n, c in sorted(fixtures)[:8]) or "<p>Chưa lấy được lịch.</p>"
    warn = f"<p><small>Không tải được: {html.escape(', '.join(errors))}</small></p>" if errors else ""
    pool = [i for i in (team_items or items)
            if now - i["when"] < timedelta(days=7) and not PREVIEW.search(i["title"])]
    others_news = [i for i in other_items if now - i["when"] < timedelta(days=7)]
    is_pv = lambda i: bool(PREVIEW.search(i["title"]))
    previews = [i for i in recent if is_pv(i)]
    others = [i for i in recent if not is_pv(i)]
    foreign_html = ("<h2>Báo nước ngoài (tiếng Anh)</h2>" +
                    news_html([dict(item=i, sources={i["source"]}) for i in foreign])) if foreign else ""
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Tin Arsenal</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:auto;padding:16px}}
h1,h2{{color:#db0007}}article{{border-bottom:1px solid #8884;padding:10px 0}}a{{color:inherit;font-weight:600}}
p{{margin:4px 0}}body{{min-height:100vh;touch-action:pan-y pinch-zoom}}.player,.play{{display:block;width:100%;aspect-ratio:16/9;position:relative}}.play{{padding:0;border:0;background:#000;border-radius:8px;overflow:hidden}}
.play img{{width:100%;height:100%;object-fit:cover;display:block}}.play span{{position:absolute;inset:0;margin:auto;width:56px;height:40px;line-height:40px;background:#db0007;color:#fff;border-radius:10px}}
.player iframe{{width:100%;height:100%;border:0;border-radius:8px}}nav{{position:sticky;top:0;z-index:10;display:flex;gap:6px;padding:8px 0;background:Canvas}}
nav button{{flex:1;padding:8px 2px;border:1px solid #db0007;border-radius:8px;background:none;color:inherit;font:600 13px system-ui}}
nav button.on{{background:#db0007;color:#fff}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{padding:8px 2px;text-align:center;border-bottom:1px solid #8884}}
th.team,td.team{{text-align:left}}td.team img{{vertical-align:middle;object-fit:contain;margin-right:4px}}article.me{{background:#db000714}}tr.me{{background:#db000722;font-weight:600}}
tr.z1 td:first-child{{border-left:4px solid #15803d}}tr.z2 td:first-child{{border-left:4px solid #d97706}}tr.z3 td:first-child{{border-left:4px solid #b91c1c}}
summary{{padding:12px 0;font-weight:600;border-bottom:1px solid #8884}}summary i{{display:inline-block;width:18px;margin-left:3px;border-radius:4px;color:#fff;font:normal 700 11px/18px system-ui;text-align:center}}
i.T{{background:#15803d}}i.H{{background:#6b7280}}i.B{{background:#b91c1c}}
.sub{{display:flex;gap:4px;padding:8px 0}}.sub button{{flex:1;padding:8px 2px;border:0;border-bottom:3px solid transparent;background:none;color:inherit;font:600 13px system-ui}}
.sub button.on{{border-color:#db0007;color:#db0007}}h3{{font-size:18px;line-height:1.35;margin:8px 0 4px}}
article>a>img{{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:8px}}small{{opacity:.7}}:root{{color-scheme:light dark}}</style>
<h1>Tin Arsenal</h1><small>Cập nhật {now.astimezone(VN):%d/%m/%Y %H:%M} (giờ Việt Nam)</small>{warn}
<nav><button data-t="lich">Lịch</button><button data-t="tin">Tin tức</button><button data-t="c1">Cúp C1</button><button data-t="video">Video</button><button data-t="bxh">BXH</button></nav>
<section id="lich">{sub_tabs("lich", ["Lịch & Nhận định", "Kết quả Big 6"])}<div class="league" data-s="lich" data-l="0"><h2>Lịch thi đấu</h2>{matches}<h2>Nhận định</h2>{news_html(group(previews)) if previews or not foreign else ""}{foreign_html}</div><div class="league" data-s="lich" data-l="1">{results_html(results)}</div></section>
<section id="tin">{sub_tabs("tin", ["Tin Big 6", "Chuyển nhượng", "Giải khác"])}<div class="league" data-s="tin" data-l="0"><h2>Tin tức Big 6</h2>{by_team_html([i for i in pool if not is_tr(i)])}</div><div class="league" data-s="tin" data-l="1"><h2>Chuyển nhượng Big 6</h2><p><a href="https://baomoi.com/arsenal-t31093014.epi">Xem thêm tin Arsenal trên Báo Mới →</a></p>{by_team_html([i for i in pool if is_tr(i)])}</div><div class="league" data-s="tin" data-l="2"><h2>Tin giải khác</h2>{other_leagues_html(others_news)}</div></section>
<section id="c1">{sub_tabs("c1", ["Bảng xếp hạng", "Lịch thi đấu"])}<div class="league" data-s="c1" data-l="0"><h2>Vòng phân hạng</h2><p><small>Xanh: 1–8 vào thẳng vòng 1/8 · Vàng: 9–24 đá play-off · Đỏ: 25–36 bị loại. <a href="https://www.uefa.com/uefachampionsleague/standings/">Xem trên UEFA.com →</a></small></p>{table_html(c1, True)}</div><div class="league" data-s="c1" data-l="1"><h2>Các trận sắp tới</h2><p><small>Giờ Việt Nam</small></p>{c1_matches_html(c1_matches)}</div></section>
<section id="video">{videos_html(videos)}</section>
<section id="bxh">{tables_html(tables)}</section>
<script>
const tabs=document.querySelectorAll("nav button");
function show(id){{
  if(!document.getElementById(id))id="lich";
  document.querySelectorAll("section").forEach(x=>x.hidden=x.id!==id);
  tabs.forEach(x=>x.className=x.dataset.t===id?"on":"");
}}
tabs.forEach(x=>x.onclick=()=>{{history.replaceState(null,"","#"+x.dataset.t);show(x.dataset.t);scrollTo(0,0)}});
show(location.hash.slice(1));
// Bấm ảnh mới tải trình phát YouTube; mỗi lúc chỉ phát một video.
let playing=null;
function stopVideo(){{
  if(playing){{playing.box.innerHTML=playing.html;playing=null}}
}}
document.addEventListener("click",e=>{{
  const b=e.target.closest(".play");
  if(!b){{if(e.target.closest("nav button"))stopVideo();return}}
  stopVideo();
  const box=b.parentNode;
  playing={{box,html:box.innerHTML}};
  box.innerHTML=`<iframe src="https://www.youtube-nocookie.com/embed/${{box.dataset.id}}?autoplay=1&playsinline=1" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>`;
}});
// Tab con của từng giải trong mục Video và BXH.
const subs=[...document.querySelectorAll(".sub button")];
const leagues=[...document.querySelectorAll(".league")];
function showLeague(sec,n){{
  leagues.forEach(x=>{{if(x.dataset.s===sec)x.hidden=x.dataset.l!==n}});
  subs.forEach(x=>{{if(x.dataset.s===sec)x.className=x.dataset.l===n?"on":""}});
}}
subs.forEach(x=>x.onclick=()=>{{stopVideo();showLeague(x.dataset.s,x.dataset.l);scrollTo(0,0)}});
showLeague("tin","0");showLeague("c1","0");showLeague("lich","0");showLeague("video","0");showLeague("bxh","0");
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
  const step=dx<0?1:-1,list=[...tabs],i=list.findIndex(b=>b.className==="on");
  // Trong mục có tab con, vuốt qua các giải trước rồi mới sang tab chính khác.
  const mine=subs.filter(b=>b.dataset.s===list[i].dataset.t);
  if(mine.length){{
    const sub=mine[mine.findIndex(b=>b.className==="on")+step];
    if(sub){{sub.click();return}}
  }}
  const next=list[i+step];
  if(next){{stopVideo();next.click()}}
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
    team_items = [i for i in items if teams_in(i)]
    other_items = [i for i in items if any(in_league(i, x) for x in OTHER_NEWS.values())]
    items = [i for i in items if ARSENAL.search(text(i))]
    add_missing_images([i for i in {i["link"]: i for i in items + team_items + other_items}.values()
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
    c1_table = collect_c1(errors)
    c1_matches = collect_c1_matches(c1_table, now, errors)
    pathlib.Path("site/index.html").write_text(render(items, fixtures, errors, now, c1_matches, foreign, collect_videos(now, errors), collect_tables(errors), collect_results(errors), c1_table, team_items, other_items), encoding="utf-8")

if __name__ == "__main__":
    main()
