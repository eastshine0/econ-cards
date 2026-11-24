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


def already_on_instagram(first_line: str):
    """최근 게시물 중 캡션 첫 줄이 같은 게 있으면 그 게시물을 돌려준다 (중복 게시 = 스팸 신호 방지)."""
    res = call("GET", f"{USER}/media", fields="id,caption,permalink,timestamp", limit="15")
    for m in res.get("data", []):
        if (m.get("caption") or "").strip().splitlines()[:1] == [first_line]:
            return m
    return None


def publish(folder: Path):
    post_file = folder / "post.json"
    done_file = folder / "published.json"
    if done_file.exists():
        print(f"[skip] {folder}: 이미 게시됨 ({done_file})")
        return None
    post = json.loads(post_file.read_text(encoding="utf-8"))
    caption = post["caption"].strip()
    if len(caption) > 2200:
        raise IGError(f"캡션 {len(caption)}자 — 2,200자 초과")
    if caption.count("#") > 30:
        raise IGError("해시태그 30개 초과")
    first_line = caption.splitlines()[0]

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

    dup = already_on_instagram(first_line)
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
    """아직 published.json 이 없는 최근 post.json 폴더들 (오래된 건 실수로 올리지 않게 제외)."""
    today = datetime.now(timezone.utc).date()
    out = []
    for post in sorted(Path(".").glob("*/[0-9]*/post.json")):
        folder = post.parent
        try:
            d = datetime.strptime(folder.name, "%Y%m%d").date()
        except ValueError:
            continue
        if (today - d).days <= max_age_days and not (folder / "published.json").exists():
            out.append(str(folder))
    return out


def main(paths):
    if paths == ["--pending"]:
        paths = pending()
        print(f"게시 대기: {paths or '없음'}")
    failed = False
    for p in paths:
        folder = Path(p)
        if folder.name == "post.json":
            folder = folder.parent
        try:
            publish(folder)
        except Exception as e:  # 한 폴더 실패가 다른 폴더를 막지 않게
            failed = True
            print(f"::error::{folder}: {e}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
