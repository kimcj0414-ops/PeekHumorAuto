"""스치듯 어른(@glimpse_0.0) 명언 카드뉴스 자동 업로드 (Threads, 인스타는 연결 후).

sets/NNN.json 중 status 가 approved 인 세트를 번호 순서대로,
하루 1번 밤 9시대(한국시간) 무작위 시각에 5장 묶음으로 올린다.
사용법: python scripts/post.py run | check | now
"""
import datetime, glob, hashlib, json, os, sys, time, urllib.parse, urllib.request

KST = datetime.timezone(datetime.timedelta(hours=9))
TH = "https://graph.threads.net/v1.0"
TOKEN = os.environ.get("THREADS_TOKEN", "")
IG_TOKEN = os.environ.get("IG_TOKEN", "")
IG_USER = os.environ.get("IG_USER_ID", "")
IG = "https://graph.facebook.com/v22.0"
REPO = os.environ.get("GITHUB_REPOSITORY", "kimcj0414-ops/PeekHumorAuto")
HOUR, MINUTE = 17, 12  # 매번 같은 시각 (2026-12-13 사용자 지정: 오후 5시 12분)


def call(method, url, params):
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url + "?" + data.decode()) if method == "GET" else urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url.split('?')[0]} -> {e.code}: {e.read().decode()[:300]}")


def wait_ready(get_status, what, tries=30):
    for _ in range(tries):
        st = get_status()
        if st in ("FINISHED", "PUBLISHED"):
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"{what} 처리 실패: {st}")
        time.sleep(5)
    raise RuntimeError(f"{what} 처리 시간 초과")


def threads_post(urls, text):
    kids = []
    for u in urls:
        kids.append(call("POST", f"{TH}/me/threads", {"media_type": "IMAGE", "image_url": u, "is_carousel_item": "true", "access_token": TOKEN})["id"])
    for k in kids:
        wait_ready(lambda k=k: call("GET", f"{TH}/{k}", {"fields": "status", "access_token": TOKEN}).get("status"), "Threads 사진")
    c = call("POST", f"{TH}/me/threads", {"media_type": "CAROUSEL", "children": ",".join(kids), "text": text[:500], "access_token": TOKEN})
    wait_ready(lambda: call("GET", f"{TH}/{c['id']}", {"fields": "status", "access_token": TOKEN}).get("status"), "Threads 묶음")
    pub = call("POST", f"{TH}/me/threads_publish", {"creation_id": c["id"], "access_token": TOKEN})
    try:
        link = call("GET", f"{TH}/{pub['id']}", {"fields": "permalink", "access_token": TOKEN}).get("permalink", "")
    except Exception:
        link = ""
    return {"id": pub["id"], "permalink": link}


def threads_retry(urls, text, tries=3):
    last = None
    for n in range(tries):
        try:
            return threads_post(urls, text)
        except Exception as e:
            last = e; print(f"[Threads] {n+1}번째 실패: {str(e)[:200]}"); time.sleep(60)
    raise last


def ig_post(urls, caption):
    kids = [call("POST", f"{IG}/{IG_USER}/media", {"image_url": u, "is_carousel_item": "true", "access_token": IG_TOKEN})["id"] for u in urls]
    for k in kids:
        wait_ready(lambda k=k: call("GET", f"{IG}/{k}", {"fields": "status_code", "access_token": IG_TOKEN}).get("status_code"), "인스타 사진")
    c = call("POST", f"{IG}/{IG_USER}/media", {"media_type": "CAROUSEL", "children": ",".join(kids), "caption": caption[:2200], "access_token": IG_TOKEN})
    wait_ready(lambda: call("GET", f"{IG}/{c['id']}", {"fields": "status_code", "access_token": IG_TOKEN}).get("status_code"), "인스타 묶음")
    pub = call("POST", f"{IG}/{IG_USER}/media_publish", {"creation_id": c["id"], "access_token": IG_TOKEN})
    try:
        link = call("GET", f"{IG}/{pub['id']}", {"fields": "permalink", "access_token": IG_TOKEN}).get("permalink", "")
    except Exception:
        link = ""
    return {"id": pub["id"], "permalink": link}


def sets():
    out = []
    for f in sorted(glob.glob("sets/*.json")):
        out.append((f, json.load(open(f, encoding="utf-8"))))
    return out


def urls_for(f, s):
    d = f[:-5]
    return [f"https://raw.githubusercontent.com/{REPO}/main/{d}/card_{i}.png" for i in range(1, len(s["cards"]) + 1)]


def text_for(s, ig=False):
    tags = " ".join(s.get("hashtags", [])[:8])
    if ig:
        return f"{s.get('caption','')}\n\n{tags}".strip()
    return s.get("caption", "").strip()  # Threads는 해시태그 대신 글만


def publish_set(f, s):
    pubs = s.setdefault("published", {})
    urls = urls_for(f, s)
    errors = []
    if "threads" not in pubs and TOKEN:
        try:
            pubs["threads"] = threads_retry(urls, text_for(s)); pubs["threads"]["at"] = now_s()
            print("Threads 완료:", pubs["threads"]["permalink"])
        except Exception as e:
            errors.append(f"Threads: {e}")
    if "instagram" not in pubs and IG_TOKEN and IG_USER:
        try:
            pubs["instagram"] = ig_post(urls, text_for(s, ig=True)); pubs["instagram"]["at"] = now_s()
            print("인스타 완료:", pubs["instagram"]["permalink"])
        except Exception as e:
            errors.append(f"인스타: {e}")
    if errors:
        s["errors"] = errors
    else:
        s.pop("errors", None)
        s["status"] = "published"
        s["published_at"] = min(v["at"] for v in pubs.values())
    json.dump(s, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return not errors


def now_s():
    return datetime.datetime.now(KST).isoformat(timespec="minutes")


def recent_post(all_sets, hours=12):
    """마지막 게시가 hours시간 안이면 True (같은 세트가 겹쳐 올라가는 사고 방지)."""
    last = [datetime.datetime.fromisoformat(s["published_at"]) for _, s in all_sets if s.get("published_at")]
    return bool(last) and datetime.datetime.now(KST) - max(last) < datetime.timedelta(hours=hours)


def run(force=False, override=False):
    now = datetime.datetime.now(KST)
    all_sets = sets()
    ok = True
    for f, s in all_sets:  # 한쪽만 올라간 세트는 먼저 마저 올리기
        if s.get("status") == "approved" and s.get("published"):
            print("마저 올리기:", f); ok = publish_set(f, s) and ok
    if not force:
        if now.date().toordinal() % 2 == 1:  # 격일: 홀수 날은 팩트의 무게 차례 (2026-12-06 = 스치듯 어른)
            print("오늘은 팩트의 무게 차례예요 (스치듯 어른은 내일)."); return ok
        target = MINUTE
        # GitHub 예약 실행이 몇 시간씩 늦거나 빠져서(2026-12) 자정 전까지 따라잡는다
        if not ((now.hour == HOUR and now.minute >= target) or HOUR < now.hour <= 23):
            # GitHub 예약 실행은 하루 몇 번만, 아무 때나 깨어난다(2026-12). 목표까지 5시간 40분 안이면 기다렸다가 올린다.
            import time
            tgt = now.replace(hour=HOUR, minute=target, second=0, microsecond=0)
            wait = (tgt - now).total_seconds()
            if 0 < wait <= 5 * 3600 + 40 * 60:
                print(f"목표 시각 {HOUR}:{target:02d}까지 {int(wait // 60)}분 기다렸다가 올려요."); sys.stdout.flush()
                time.sleep(wait + 5)
                now = datetime.datetime.now(KST)
            else:
                print(f"올릴 시간이 아니에요 (오늘 목표 {HOUR}:{target:02d})."); return ok
        if any(str(s.get("published_at", "")).startswith(now.date().isoformat()) for _, s in all_sets):
            print("오늘은 이미 올렸어요."); return ok
    if force and not override and recent_post(all_sets):
        print("최근 12시간 안에 이미 올렸어요. 그래도 올리려면 mode=force 로 실행하세요."); return ok
    if not any(s.get("status") == "approved" and not s.get("published") for _, s in all_sets):
        import vault  # 올릴 시각이 됐을 때만 비공개 보관소에서 한 세트를 가져온다 (2026-12)
        if vault.bring_peek():
            all_sets = sets()
    nxt = next(((f, s) for f, s in all_sets if s.get("status") == "approved" and not s.get("published")), None)
    if not nxt:
        print("승인된 세트가 없어요."); return ok
    print("올리는 중:", nxt[0])
    ok = publish_set(*nxt) and ok
    left = sum(1 for _, s in sets() if s.get("status") == "approved")
    print(f"남은 승인 세트 {left}개")
    return ok


def check():
    me = call("GET", f"{TH}/me", {"fields": "username,name", "access_token": TOKEN})
    print(f"Threads 연결 OK: @{me.get('username')} ({me.get('name')})")
    if IG_TOKEN and IG_USER:
        print("인스타:", call("GET", f"{IG}/{IG_USER}", {"fields": "username", "access_token": IG_TOKEN}))
    else:
        print("인스타: 아직 연결 안 됨")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    r = {"run": run, "check": check, "now": lambda: run(force=True),
         "force": lambda: run(force=True, override=True)}[mode]()
    sys.exit(0 if r in (None, True) else 1)
