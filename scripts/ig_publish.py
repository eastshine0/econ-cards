"""Instagram 직접 게시 (Buffer 대체).

kr/YYYYMMDD/post.json 또는 us/YYYYMMDD/post.json 을 읽어
Instagram API(Instagram 로그인 방식, 무료)로 캐러셀 또는 릴스를 게시하고,
결과를 같은 폴더의 published.json 에 남긴다.

post.json 형식
{
  "caption": "인스타 캡션 전체",
  "images": ["KR_20261125_slide1.jpg", ...],   # 캐러셀(2~10장), 폴더 기준 상대경로
  "video": "KR_20261125_reel.mp4",             # 선택: 있으면 릴스로 게시(images 무시)
  "cover": "KR_20261125_slide1.jpg"            # 선택: 릴스 커버 이미지
}

같은 폴더의 reel.json 은 릴스 전용(형식은 post.json 과 같고 video 필수).
  "not_before": "2026-12-14T20:30:00+09:00"    # 선택: 이 시각 전에는 게시하지 않음(예약)
  결과는 published_reel.json 에 남는다. 예약 시각은 30분마다 도는 스케줄이 확인한다.

환경 변수
  IG_ACCESS_TOKEN  (필수) Instagram 장기 액세스 토큰 — GitHub 저장소 Secret 에 저장
  IG_USER_ID       (선택) 비우면 'me'
  GITHUB_REPOSITORY, GITHUB_SHA  Actions 가 자동으로 넣어줌 (이미지 공개 URL 생성용)
  DRY_RUN=1        실제 게시 없이 검사만
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://graph.instagram.com/" + os.environ.get("IG_GRAPH_VERSION", "v23.0")
TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")
USER = os.environ.get("IG_USER_ID") or "me"
REPO = os.environ.get("GITHUB_REPOSITORY", "eastshine0/econ-cards")
SHA = os.environ.get("GITHUB_SHA", "main")
DRY = os.environ.get("DRY_RUN") == "1"


class IGError(Exception):
    pass


def call(method, path, **params):
    params["access_token"] = TOKEN
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    if method == "GET":
        url, data = url + "?" + data.decode(), None
    req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise IGError(f"{method} {path} -> HTTP {e.code}: {body[:500]}") from None


def public_url(folder: Path, name: str) -> str:
    rel = (folder / name).as_posix()
    return f"https://raw.githubusercontent.com/{REPO}/{SHA}/{urllib.parse.quote(rel)}"


def check_url(url: str, kind: str):
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=30) as r:
        ctype = r.headers.get("Content-Type", "")
    # raw.githubusercontent 는 jpg 를 image/jpeg, mp4 를 application/octet-stream 으로 줄 수 있다
    if kind == "image" and "image/jpeg" not in ctype:
        raise IGError(f"JPEG 가 아님 ({ctype}): {url}  — 인스타 API 는 JPEG 만 받습니다")


def wait_ready(container_id: str, timeout_s: int):
    end = time.time() + timeout_s
    while time.time() < end:
        st = call("GET", container_id, fields="status_code,status").get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise IGError(f"컨테이너 {container_id} 상태 {st}")
        time.sleep(5)
    raise IGError(f"컨테이너 {container_id} 준비 시간 초과")


KINDS = {"post": ("post.json", "published.json"),
         "reel": ("reel.json", "published_reel.json")}
MARKERS = ("🗓", "🎬")  # 루틴이 캡션 마지막 줄에 넣는 날짜 표시


def already_on_instagram(caption: str):
    """최근 게시물 중 같은 날짜 표시(마지막 줄) 또는 같은 첫 줄을 가진 게 있으면 돌려준다 (중복 게시 = 스팸 신호 방지)."""
    lines = caption.splitlines()
    first, last = lines[0], lines[-1].strip()
    use_last = last.startswith(MARKERS)
    res = call("GET", f"{USER}/media", fields="id,caption,permalink,timestamp", limit="15")
    for m in res.get("data", []):
        their = (m.get("caption") or "").strip().splitlines() or [""]
        if (use_last and their[-1].strip() == last) or (not use_last and their[0] == first):
            return m
    return None


def parse_time(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def publish(folder: Path, kind: str = "post"):
    src, done = KINDS[kind]
    post_file = folder / src
    done_file = folder / done
    if done_file.exists():
        print(f"[skip] {folder}: 이미 게시됨 ({done_file})")
        return None
    post = json.loads(post_file.read_text(encoding="utf-8"))
    if kind == "reel" and not post.get("video"):
        raise IGError("reel.json 에 video 가 없습니다")
    nb = post.get("not_before")
    if nb and datetime.now(timezone.utc) < parse_time(nb) and os.environ.get("IGNORE_SCHEDULE") != "1":
        print(f"[wait] {folder}/{src}: 예약 시각 {nb} 전이라 대기")
        return None
    caption = post["caption"].strip()
    if len(caption) > 2200:
        raise IGError(f"캡션 {len(caption)}자 — 2,200자 초과")
    if caption.count("#") > 30:
        raise IGError("해시태그 30개 초과")

    video = post.get("video")
    images = post.get("images") or []
    if not video and not (2 <= len(images) <= 10):
        raise IGError(f"캐러셀 이미지는 2~10장이어야 합니다 (현재 {len(images)}장)")
    # Actions 는 이미지 없이 post.json 만 체크아웃하므로, 공개 URL 로 존재·형식을 확인한다
    for name in ([video] if video else images):
        check_url(public_url(folder, name), "video" if name == video else "image")

    if DRY:
        print(f"[dry-run] {folder}: {'릴스' if video else f'캐러셀 {len(images)}장'} / 캡션 {len(caption)}자 OK")
        return None
    if not TOKEN:
        raise IGError("IG_ACCESS_TOKEN 이 비어 있습니다 (GitHub Secret 확인)")

    dup = already_on_instagram(caption)
    if dup:
        print(f"[skip] 같은 첫 줄의 게시물이 이미 있음: {dup.get('permalink')}")
        result = {"status": "already_posted", **dup}
    else:
        if video:
            params = {"media_type": "REELS", "video_url": public_url(folder, video),
                      "caption": caption, "share_to_feed": "true"}
            if post.get("cover"):
                params["cover_url"] = public_url(folder, post["cover"])
            cid = call("POST", f"{USER}/media", **params)["id"]
            wait_ready(cid, 600)
        else:
            children = []
            for name in images:
                c = call("POST", f"{USER}/media", image_url=public_url(folder, name),
                         is_carousel_item="true")["id"]
                children.append(c)
            for c in children:
                wait_ready(c, 120)
            cid = call("POST", f"{USER}/media", media_type="CAROUSEL",
                       children=",".join(children), caption=caption)["id"]
            wait_ready(cid, 180)
        # 게시는 딱 한 번. 실패해도 자동 재시도하지 않는다 (재시도 = 중복 게시 위험)
        media_id = call("POST", f"{USER}/media_publish", creation_id=cid)["id"]
        info = call("GET", media_id, fields="id,permalink,timestamp")
        result = {"status": "published", **info}
        print(f"[ok] {folder}: {info.get('permalink')}")

    result["published_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    done_file.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def pending(max_age_days=3):
    """아직 게시 기록이 없는 최근 post.json / reel.json 들 (오래된 건 실수로 올리지 않게 제외)."""
    today = datetime.now(timezone.utc).date()
    out = []
    for kind, (src, done) in KINDS.items():
        for f in sorted(Path(".").glob(f"*/[0-9]*/{src}")):
            folder = f.parent
            try:
                d = datetime.strptime(folder.name, "%Y%m%d").date()
            except ValueError:
                continue
            if (today - d).days <= max_age_days and not (folder / done).exists():
                out.append((folder, kind))
    return out


def check_token():
    """게시 없이 토큰만 검사: 계정 이름과 24시간 게시 한도를 읽는다 (토큰 값은 출력하지 않음)."""
    if not TOKEN:
        raise IGError("IG_ACCESS_TOKEN 이 비어 있습니다 (GitHub Secret 확인)")
    me = call("GET", USER, fields="user_id,username,account_type,media_count")
    print(f"[check] 계정 @{me.get('username')} ({me.get('account_type')}), 게시물 {me.get('media_count')}개")
    lim = call("GET", f"{USER}/content_publishing_limit", fields="config,quota_usage")
    print(f"[check] 게시 한도: {json.dumps(lim.get('data', lim), ensure_ascii=False)}")


def main(args):
    if args == ["--check"]:
        try:
            check_token()
        except Exception as e:
            print(f"::error::토큰 검사 실패: {e}")
            sys.exit(1)
        return
    if args == ["--pending"]:
        jobs = pending()
        print(f"게시 대기: {[f'{f}/{KINDS[k][0]}' for f, k in jobs] or '없음'}")
    else:
        jobs = []
        for a in args:  # 폴더(kr/20261211) 또는 파일(kr/20261211/reel.json)
            p = Path(a)
            if p.name in ("post.json", "reel.json"):
                jobs.append((p.parent, "reel" if p.name == "reel.json" else "post"))
            else:
                jobs += [(p, k) for k, (src, _) in KINDS.items() if (p / src).exists()]
    failed = False
    for folder, kind in jobs:
        try:
            publish(folder, kind)
        except Exception as e:  # 한 건 실패가 다른 건을 막지 않게
            failed = True
            print(f"::error::{folder}/{KINDS[kind][0]}: {e}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
