#!/usr/bin/env python3
"""Robot Radar 수집기 (파이썬 표준 라이브러리만 사용).

매일 한 번 실행하면 논문·뉴스·커뮤니티·블로그·연구실 소식을 모아
data/latest.json, data/data.js, data/history/YYYY-MM-DD.json 을 만든다.
"""
import datetime as dt
import email.utils
import hashlib
import html
import json
import math
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
HIST = DATA / "history"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
UA = {"User-Agent": "Mozilla/5.0 (RobotRadar/0.1; personal news dashboard)"}
NOW = dt.datetime.now(dt.timezone.utc)
KST = dt.timezone(dt.timedelta(hours=9))
MAX_AGE = dt.timedelta(days=4)
ATOM = "{http://www.w3.org/2005/Atom}"
status = {}  # source name -> "ok N" / error


# ---------------------------------------------------------------- helpers
def get(url, timeout=25, tries=2):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                if body[:2] == b"\x1f\x8b":  # 요청 안 해도 gzip으로 주는 서버가 있다
                    body = __import__("gzip").decompress(body)
                if "xml" not in (r.headers.get("Content-Type") or "xml") and body.lstrip()[:1] == b"<" \
                        and b"<rss" not in body[:500] and b"<feed" not in body[:500]:
                    raise ValueError("피드 대신 HTML(로그인/차단 페이지)이 왔어요")
                if not body.strip():
                    raise ValueError("빈 응답")
                return body
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2.5)


def clean(s, n=300):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:n] + ("…" if len(s) > n else "")


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def item(title, url, source, kind, lang="en", published=None, score=0,
         score_label="", summary="", extra=None):
    d = {
        "id": hashlib.sha1((url or title).encode()).hexdigest()[:12],
        "title": clean(title, 220), "url": url, "source": source, "kind": kind,
        "lang": lang, "published": published.isoformat() if published else None,
        "score": int(score or 0), "score_label": score_label,
        "summary": clean(summary),
    }
    if extra:
        d.update(extra)
    return d


def fresh(d, max_age=MAX_AGE):
    return d is None or NOW - d <= max_age


def parse_feed(raw):
    """RSS 2.0 / Atom 공통 파서 -> [(title, url, date, summary, source)]"""
    root = ET.fromstring(raw)
    out = []
    for it in root.iter("item"):
        src = it.find("source")
        out.append((it.findtext("title"), (it.findtext("link") or "").strip(),
                    parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")),
                    it.findtext("description") or "", src.text if src is not None else None))
    R1, DC = "{http://purl.org/rss/1.0/}", "{http://purl.org/dc/elements/1.1/}"
    for it in root.iter(R1 + "item"):  # RSS 1.0 (Science, Nature)
        out.append((it.findtext(R1 + "title"), (it.findtext(R1 + "link") or "").strip(),
                    parse_date(it.findtext(DC + "date")), it.findtext(R1 + "description") or "", None))
    for e in root.iter(ATOM + "entry"):
        link = None
        for l in e.findall(ATOM + "link"):
            if l.get("rel", "alternate") == "alternate":
                link = l.get("href")
                break
        out.append((e.findtext(ATOM + "title"), link or e.findtext(ATOM + "id"),
                    parse_date(e.findtext(ATOM + "published") or e.findtext(ATOM + "updated")),
                    e.findtext(ATOM + "summary") or e.findtext(ATOM + "content") or "", None))
    return out


# ---------------------------------------------------------------- sources
def src_hf_daily(conf):
    raw = json.loads(get(f"https://huggingface.co/api/daily_papers?limit={conf.get('limit', 100)}"))
    out = []
    for p in raw:
        paper = p.get("paper", {})
        pid = paper.get("id")
        out.append(item(p.get("title") or paper.get("title"), f"https://huggingface.co/papers/{pid}",
                        "HF Daily Papers", "paper", published=parse_date(p.get("publishedAt")),
                        score=paper.get("upvotes", 0), score_label="upvotes",
                        summary=p.get("summary") or paper.get("summary", ""),
                        extra={"arxiv": f"https://arxiv.org/abs/{pid}", "comments": p.get("numComments", 0)}))
    return out


def arxiv_query(q, max_results):
    url = "http://export.arxiv.org/api/query?" + urllib.parse.urlencode({
        "search_query": q, "sortBy": "submittedDate", "sortOrder": "descending",
        "max_results": max_results})
    root = ET.fromstring(get(url, timeout=40))
    res = []
    R1, DC = "{http://purl.org/rss/1.0/}", "{http://purl.org/dc/elements/1.1/}"
    for it in root.iter(R1 + "item"):  # RSS 1.0 (Science, Nature)
        out.append((it.findtext(R1 + "title"), (it.findtext(R1 + "link") or "").strip(),
                    parse_date(it.findtext(DC + "date")), it.findtext(R1 + "description") or "", None))
    for e in root.iter(ATOM + "entry"):
        authors = [a.findtext(ATOM + "name") for a in e.findall(ATOM + "author")]
        res.append({"title": e.findtext(ATOM + "title"), "url": e.findtext(ATOM + "id"),
                    "published": parse_date(e.findtext(ATOM + "published")),
                    "summary": e.findtext(ATOM + "summary"), "authors": authors})
    return res


def src_arxiv(conf):
    out = []
    for i, q in enumerate(conf):
        if i:
            time.sleep(3.2)  # arXiv 요청 간격 권고
        for r in arxiv_query(q["q"], q.get("max", 50)):
            if fresh(r["published"], dt.timedelta(days=5)):
                out.append(item(r["title"], r["url"], q["name"], "paper", published=r["published"],
                                summary=r["summary"], extra={"authors": r["authors"][:6]}))
    return out


def src_hn(queries):
    since = int((NOW - MAX_AGE).timestamp())
    seen, out = set(), []
    for q in queries:
        url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({
            "query": q, "tags": "story", "numericFilters": f"created_at_i>{since},points>3", "hitsPerPage": 30})
        for h in json.loads(get(url))["hits"]:
            if h["objectID"] in seen:
                continue
            seen.add(h["objectID"])
            disc = f"https://news.ycombinator.com/item?id={h['objectID']}"
            out.append(item(h.get("title"), h.get("url") or disc, "Hacker News", "community",
                            published=parse_date(h.get("created_at")), score=h.get("points", 0),
                            score_label="points", extra={"discussion": disc, "comments": h.get("num_comments", 0),
                                                       "_filter": True}))
    return out


def src_reddit(subs):
    out = []
    for i, sub in enumerate(subs):
        if i:
            time.sleep(1.5)
        try:
            entries = parse_feed(get(f"https://old.reddit.com/r/{sub}/top/.rss?t=day&limit=15"))
        except Exception as e:  # 레딧은 자주 막힌다: 하나 실패해도 계속
            status[f"reddit/{sub}"] = f"error: {e}"[:80]
            continue
        n = len(entries)
        for rank, (t, u, d, s, _) in enumerate(entries):
            # RSS에는 점수가 없어서 '오늘의 TOP 순위'를 점수 대용으로 쓴다
            out.append(item(t, u, f"r/{sub}", "community", published=d, score=max(n - rank, 1) * 10,
                            score_label="reddit top", summary=s))
    return out


def src_gnews(queries):
    out = []
    for q in queries:
        lang = q.get("lang", "ko")
        params = {"q": q["q"] + " when:3d", "hl": "ko" if lang == "ko" else "en-US",
                  "gl": "KR" if lang == "ko" else "US", "ceid": "KR:ko" if lang == "ko" else "US:en"}
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)
        for t, u, d, s, src in parse_feed(get(url))[:15]:
            title = t or ""
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3]
            if fresh(d):
                out.append(item(title, u, src or "Google News", "news", lang=lang, published=d,
                                extra={"query": q["q"]}))
    return out


def src_rss(conf):
    out = []
    for t, u, d, s, _ in parse_feed(get(conf["url"]))[:40]:
        age = dt.timedelta(days={"blog": 14, "news": 7, "paper": 60}.get(conf["kind"], 4))
        if fresh(d, age):
            out.append(item(t, u, conf["name"], conf["kind"], lang=conf.get("lang", "en"), published=d,
                            summary=s, extra={"_filter": conf.get("filter", False),
                                              **({"via": "journal"} if conf.get("journal") else {})}))
    return out


def src_openalex(conf):
    """하루 1번만 새로 받고, 실패하면(무료 한도 429 등) 마지막 성공 결과를 쓴다."""
    cache = DATA / "openalex_cache.json"
    old = json.loads(cache.read_text()) if cache.exists() else None
    if old and NOW - parse_date(old["fetched_at"]) < dt.timedelta(hours=12):
        return old["items"]
    try:
        items = _openalex(conf)
    except Exception:
        if old:
            return old["items"]
        raise
    if items:
        DATA.mkdir(exist_ok=True)
        cache.write_text(json.dumps({"fetched_at": NOW.isoformat(), "items": items}, ensure_ascii=False))
    return items


def _openalex(conf):
    """OpenAlex: 학회·저널·arXiv를 통틀어 최근 N일 논문을 피인용 순으로."""
    since = (NOW - dt.timedelta(days=conf.get("days", 90))).date().isoformat()
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode({
        "filter": f"title_and_abstract.search:{conf['query']},from_publication_date:{since},"
                  f"to_publication_date:{NOW.date().isoformat()},type:!paratext",
        "sort": "cited_by_count:desc", "per-page": conf.get("per_page", 40),
        "select": "id,doi,title,publication_date,cited_by_count,primary_location,type,authorships"})
    out = []
    for w in json.loads(get(url, timeout=40))["results"]:
        loc = w.get("primary_location") or {}
        venue = (loc.get("source") or {}).get("display_name") or "기타"
        link = loc.get("landing_page_url") or w.get("doi") or w["id"]
        authors = [a["author"]["display_name"] for a in (w.get("authorships") or [])[:6] if a.get("author")]
        out.append(item(w.get("title") or "", link, venue, "paper",
                        published=parse_date(w.get("publication_date")), score=w.get("cited_by_count", 0),
                        score_label="citations", extra={"via": "openalex", "authors": authors,
                                                        "ptype": w.get("type")}))
    return out


# ---------------------------------------------------------------- keywords
def compile_keywords():
    pats = []
    for k in CFG["keywords"]:
        parts = []
        for term in k["terms"]:
            t = re.escape(term.lower())
            parts.append(rf"(?<![a-z0-9]){t}(?![a-z0-9])" if re.match(r"^[a-z0-9 .\-π]+$", term.lower()) else t)
        pats.append((k, re.compile("|".join(parts))))
    return pats


def tag(items, pats):
    for it in items:
        text = (it["title"] + " " + it.get("summary", "")).lower()
        title = it["title"].lower()
        kws = [k["kw"] for k, p in pats if p.search(text)]
        it["keywords"] = kws
        it["cats"] = sorted({k["cat"] for k, p in pats if k["kw"] in kws})
        it["_title_kws"] = [k["kw"] for k, p in pats if p.search(title)]
    return items


def engagement(it):
    if it["kind"] == "news":
        return 2.0
    return 1.0 + math.log1p(it["score"] + it.get("comments", 0))


def rank_keywords(items, prev):
    agg = {}
    # 키워드 순위는 최근 4일 글만으로 계산 (블로그 14일치가 순위를 왜곡하지 않게)
    items = [x for x in items if x["published"] and x.get("via") != "openalex"
             and fresh(parse_date(x["published"]))]
    for it in items:
        w = engagement(it)
        for kw in it["keywords"]:
            a = agg.setdefault(kw, {"score": 0.0, "count": 0, "sources": set()})
            a["score"] += w * (1.5 if kw in it["_title_kws"] else 1.0)
            a["count"] += 1
            a["sources"].add(it["kind"])
    cats = {k["kw"]: k["cat"] for k in CFG["keywords"]}
    ranked = sorted(agg.items(), key=lambda x: -x[1]["score"])
    prev_rank = {kw: i + 1 for i, kw in enumerate(prev)} if prev else {}
    out = []
    for i, (kw, a) in enumerate(ranked):
        top = sorted((x for x in items if kw in x["keywords"]), key=lambda x: -engagement(x))[:12]
        out.append({"rank": i + 1, "kw": kw, "cat": cats.get(kw), "score": round(a["score"], 1),
                    "count": a["count"], "kinds": sorted(a["sources"]),
                    "prev_rank": prev_rank.get(kw), "top": [x["id"] for x in top]})
    return out


# ---------------------------------------------------------------- word cloud
STOP = set("""a an the and or of to in on for with by from at as is are was were be been being it its this that
these those i you he she we they my your our their me us them not no yes but if then so than too very can could will
would should may might must do does did done have has had having just about into over under after before again more
most some any all each other such only own same also how what when where which who whom why new show hn ask tell via
using use used vs versus now get gets got make makes made one two three first last best way ways need needs don't
doesn't can't isn't it's i'm you're what's here there out up down off let lets like want going year years day days
week time times inside without within through every per still really even much many back free big small good bad
better worse people thing things look looks part his her him than across our you'd we're they're don't de la el pdf
introducing announcing building build built help helps work works working run runs running based part via vs ai
model models research open faster scale release released releases launch launches launched update updates guide
tutorial study paper papers report says said year's week's today latest vs. why's isn't let's company companies
startup now available official blog post series inc ceo mb html measuring decisions""".split())
STOP_KO = set("위한 대한 통해 있는 하는 했다 한다 위해 이번 지난 오늘 관련 기반 활용 발표 공개 출시 이후 가장 함께 모든 다양한 있다 없다 "
              "그리고 하지만 어떻게 무엇 정말 이제 우리 정리 소개 사용 방법 가능 대해 지원 시작 기능 위한 같은 다른 경우 등의 것은".split())
JOSA = __import__("re").compile(r"(으로부터|에서는|으로는|에서|으로|에게|까지|부터|이나|이라는|라는|하는|했다|한다|합니다|이다|의|은|는|이|가|을|를|에|와|과|도|로|만)$")


def word_cloud(items, kind, top=70):
    term_cat = []
    for k in CFG["keywords"]:
        for term in k["terms"]:
            tl = term.lower()
            pat = re.compile(rf"(?<![a-z0-9]){re.escape(tl)}(?![a-z0-9])" if re.match(r"^[a-z0-9 .\-π]+$", tl)
                             else re.escape(tl), re.I)
            term_cat.append((tl, k["cat"], pat))
    agg, disp, cat_of, proper, lower = {}, {}, {}, {}, {}
    for it in items:
        if it["kind"] not in kind:
            continue
        title, w, seen, covered = it["title"], engagement(it), set(), set()
        words = re.findall(r"[A-Za-z][A-Za-z']{3,}", title)
        titlecase = words and sum(x[0].isupper() for x in words) / len(words) > 0.6
        for tl, cat, pat in term_cat:
            m = pat.search(title)
            if m:
                key = tl
                seen.add(key); cat_of[key] = cat
                disp.setdefault(key, {}).setdefault(m.group(0), 0)
                disp[key][m.group(0)] += 1
                covered.update(tl.split())
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9.+#\-]*[A-Za-z0-9+#]|[가-힣]{2,}", title):
            if re.match(r"[가-힣]", tok):
                tok = JOSA.sub("", tok) if len(tok) > 2 else tok
                if len(tok) < 2 or tok in STOP_KO:
                    continue
            low = tok.lower().rstrip(".")
            if len(low) < 2 or low in STOP or low in covered or low.isdigit():
                continue
            if re.match(r"[A-Za-z]", tok):
                # 고유명사·기술 용어만: 대문자 섞임(ChatGPT, RTX), 숫자·기호(GPT-5), 문장형 제목 중간의 대문자 단어
                if re.search(r"[A-Z].*[A-Z]|[0-9+#]", tok[1:] if tok[0].isupper() else tok) or "-" in tok:
                    proper[low] = proper.get(low, 0) + 1
                elif tok[0].isupper() and not titlecase and not title.startswith(tok):
                    proper[low] = proper.get(low, 0) + 1
                elif tok[0].islower():
                    lower[low] = lower.get(low, 0) + 1
            else:
                proper[low] = proper.get(low, 0) + 1
            seen.add(low)
            disp.setdefault(low, {}).setdefault(tok.rstrip("."), 0)
            disp[low][tok.rstrip(".")] += 1
        for key in seen:
            a = agg.setdefault(key, [0.0, 0])
            a[0] += w
            a[1] += 1
    out = []
    for key, (score, cnt) in agg.items():
        if cnt < 2 and key not in cat_of:
            continue
        if key not in cat_of and (not proper.get(key) or lower.get(key, 0) > proper.get(key, 0)):
            continue
        word = max(disp[key].items(), key=lambda x: x[1])[0]
        out.append([word, round(score, 2), cat_of.get(key), cnt])
    out.sort(key=lambda x: -x[1])
    return out[:top]


# ---------------------------------------------------------------- labs
LAB_CACHE = DATA / "labs_cache.json"


def count_recent(lab):
    ages = [NOW - parse_date(p["published"]) for p in lab["papers"] if p["published"]]
    lab["recent30"] = sum(1 for a in ages if a <= dt.timedelta(days=30))
    lab["recent90"] = sum(1 for a in ages if a <= dt.timedelta(days=90))


def collect_labs_cached():
    key = hashlib.sha1(json.dumps([{k: v for k, v in l.items() if k in ("name", "pi", "arxiv", "news")} for l in CFG["labs"]],
                                  sort_keys=True).encode()).hexdigest()[:10]
    if LAB_CACHE.exists():
        c = json.loads(LAB_CACHE.read_text())
        age = NOW - parse_date(c["fetched_at"])
        if c.get("key") == key and age < dt.timedelta(hours=20):
            status["연구실"] = f"ok {len(c['labs'])} (캐시, {int(age.total_seconds() // 3600)}시간 전)"
            for lab in c["labs"]:  # 한 달·3개월 집계는 매번 다시 계산
                count_recent(lab)
            return c["labs"]
    labs = collect_labs()
    ok = sum(1 for l in labs if not l["error"])
    status["연구실"] = f"ok {ok}/{len(labs)}"
    if ok >= len(labs) * 0.7:
        LAB_CACHE.write_text(json.dumps({"key": key, "fetched_at": NOW.isoformat(), "labs": labs},
                                        ensure_ascii=False))
    return labs


def collect_labs():
    labs = []
    for i, lab in enumerate(CFG["labs"]):
        if i:
            time.sleep(3.2)
        papers, err = [], None
        try:
            for r in arxiv_query(lab["arxiv"], 30):
                papers.append({"title": clean(r["title"], 200), "url": r["url"],
                               "published": r["published"].isoformat() if r["published"] else None,
                               "authors": r["authors"][:5]})
        except Exception as e:
            err = str(e)[:80]
        recent30 = sum(1 for p in papers if p["published"] and NOW - parse_date(p["published"]) <= dt.timedelta(days=30))
        labs.append({**{k: lab[k] for k in ("name", "inst", "country", "pi", "focus")},
                     "papers": papers[:30], "recent30": recent30, "error": err})
        count_recent(labs[-1])

    def lab_news(lab):
        try:
            params = {"q": lab["news"] + " when:30d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
            feed = parse_feed(get("https://news.google.com/rss/search?" + urllib.parse.urlencode(params)))
            return [{"title": clean(t, 160), "url": u, "source": src,
                     "published": d.isoformat() if d else None} for t, u, d, s, src in feed[:4]]
        except Exception:
            return []

    with ThreadPoolExecutor(6) as ex:
        for lab, news in zip(labs, ex.map(lab_news, CFG["labs"])):
            lab["news"] = news
    return labs


# ---------------------------------------------------------------- main
def run(name, fn, *args):
    try:
        res = fn(*args)
        status[name] = f"ok {len(res)}"
        return res
    except Exception as e:
        status[name] = f"error: {e}"[:100]
        return []


def main():
    s = CFG["sources"]
    jobs = [("HF Daily Papers", src_hf_daily, s["hf_daily"]), ("Hacker News", src_hn, s["hn_queries"]),
            ("OpenAlex 피인용", src_openalex, s["openalex"]),
            ("Google News", src_gnews, s["gnews"])]
    if s.get("reddit"):
        jobs.append(("Reddit", src_reddit, s["reddit"]))
    jobs += [(r["name"], src_rss, r) for r in s["rss"]]
    with ThreadPoolExecutor(8) as ex:
        futs = [ex.submit(run, n, f, a) for n, f, a in jobs]
        arxiv = run("arXiv", src_arxiv, s["arxiv"])
        items = arxiv + [x for f in futs for x in f.result()]
    labs = collect_labs_cached()
    # 연구실 뉴스: 교수 이름·연구실 이름이 제목에 있는 기사만 (동명이인·엉뚱한 기사 제거)
    cfg_by = {(l["name"], l["pi"]): l for l in CFG["labs"]}
    for lab in labs:
        cfg = cfg_by.get((lab["name"], lab["pi"])) or {}
        # 표시용 정보(학교·국가·소개·교수 피인용 지표)는 캐시가 아니라 항상 최신 config에서
        for k in ("school", "inst", "country", "focus", "h", "cites", "oa_id"):
            if k in cfg:
                lab[k] = cfg[k]
        pi = lab["pi"].split("(")[0].split("·")[0].strip()
        keys = [pi] if re.search(r"[가-힣]", pi) else [pi.split()[-1]]
        keys += [lab["name"]] if len(lab["name"]) > 4 and "교수팀" not in lab["name"] else []
        extra = (cfg_by.get((lab["name"], lab["pi"])) or {}).get("news_keys", [])
        lab["news"] = [n for n in lab.get("news", []) if any(k.lower() in n["title"].lower() for k in keys + extra)]

    pats = compile_keywords()
    tag(items, pats)
    # 범용 피드(GeekNews 등)는 관심 키워드가 있는 글만 남긴다
    items = [it for it in items if not (it.pop("_filter", False) and not it["keywords"])]
    # 제목 기준 중복 제거 (점수 높은 쪽 유지)
    seen, uniq = {}, []
    for it in sorted(items, key=lambda x: -engagement(x)):
        key = re.sub(r"\W+", "", it["title"].lower())[:80]
        if key and key not in seen:
            seen[key] = 1
            uniq.append(it)
    items = uniq

    HIST.mkdir(parents=True, exist_ok=True)
    today = NOW.astimezone(KST).date().isoformat()
    prev_files = sorted(p for p in HIST.glob("*.json") if p.stem < today)
    prev = json.loads(prev_files[-1].read_text())["ranking"] if prev_files else None
    ranking = rank_keywords(items, prev)

    # 키워드별 최근 14일 추이(스파크라인)
    series_days = [p for p in prev_files[-13:]]
    series = {}
    for p in series_days:
        h = json.loads(p.read_text())
        for kw, v in h["keywords"].items():
            series.setdefault(kw, {})[p.stem] = v["count"]
    for r in ranking:
        series.setdefault(r["kw"], {})[today] = r["count"]
    days = [p.stem for p in series_days] + [today]
    for r in ranking:
        r["series"] = [series.get(r["kw"], {}).get(d, 0) for d in days]

    for it in items:
        it.pop("_title_kws", None)
    payload = {
        "generated_at": NOW.isoformat(), "generated_kst": NOW.astimezone(KST).strftime("%Y-%m-%d %H:%M"),
        "categories": CFG["categories"], "ranking": ranking, "items": items, "labs": labs,
        "ecosystem": CFG["ecosystem"], "series_days": days, "status": status,
        "wordcloud": {"community": word_cloud(items, {"community"}), "blog": word_cloud(items, {"blog"}),
                      "all": word_cloud(items, {"community", "blog"})},
    }
    DATA.mkdir(exist_ok=True)
    (DATA / "latest.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (DATA / "data.js").write_text("window.RADAR = " + json.dumps(payload, ensure_ascii=False) + ";", encoding="utf-8")
    (HIST / f"{today}.json").write_text(json.dumps({
        "ranking": [r["kw"] for r in ranking],
        "keywords": {r["kw"]: {"count": r["count"], "score": r["score"]} for r in ranking}}, ensure_ascii=False))

    print(f"items={len(items)} keywords={len(ranking)} labs={len(labs)}")
    for k, v in status.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
