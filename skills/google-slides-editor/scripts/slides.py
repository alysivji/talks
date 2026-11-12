#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["google-api-python-client", "google-auth-oauthlib", "python-dotenv"]
# ///
"""Minimal Google Slides CLI for agents. Run `slides.py --help`."""
import argparse, json, os, re, sys
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from googleapiclient.errors import HttpError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))

SCOPES = ["https://www.googleapis.com/auth/presentations",
          "https://www.googleapis.com/auth/drive.file"]
CONFIG = Path(os.environ.get("GSLIDES_CONFIG_DIR", Path.home() / ".config/google-slides-editor"))


def _login():
    creds_file = CONFIG / "credentials.json"
    cid, secret = os.environ.get("GOOGLE_CLIENT_ID"), os.environ.get("GOOGLE_CLIENT_SECRET")
    if cid and secret:
        flow = InstalledAppFlow.from_client_config({"installed": {
            "client_id": cid, "client_secret": secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"]}}, SCOPES)
    elif creds_file.exists():
        flow = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES)
    else:
        sys.exit("Set GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET in .env (see .env.example) "
                 f"or place {creds_file}. See SKILL.md 'One-time setup'.")
    print("Opening browser for Google login...", file=sys.stderr)
    return flow.run_local_server(port=0)


def credentials(force=False):
    """Load cached creds; refresh, or fall back to interactive login, as needed."""
    CONFIG.mkdir(parents=True, exist_ok=True)
    token = CONFIG / "token.json"
    creds = None
    if token.exists() and not force:
        try:
            creds = Credentials.from_authorized_user_file(token)
        except ValueError:
            creds = None
        if creds and not creds.has_scopes(SCOPES):
            creds = None  # scopes changed -> re-consent
    if creds and not creds.valid and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None  # revoked / expired refresh token
    if not creds or not creds.valid:
        creds = _login()
    token.write_text(creds.to_json())
    return creds


def service(force=False):
    return build("slides", "v1", credentials=credentials(force))


def pres_id(s):
    m = re.search(r"/presentation/d/([\w-]+)", s)
    return m.group(1) if m else s


def text_of(shape):
    return "".join(e.get("textRun", {}).get("content", "")
                   for e in shape.get("text", {}).get("textElements", []))


def walk(elements):
    for el in elements or []:
        yield el
        yield from walk(el.get("elementGroup", {}).get("children"))


def get(svc, pid):
    return svc.presentations().get(presentationId=pid).execute()


def batch(svc, pid, reqs):
    return svc.presentations().batchUpdate(presentationId=pid, body={"requests": reqs}).execute()


def notes_shape(slide):
    np = slide.get("slideProperties", {}).get("notesPage", {})
    sid = np.get("notesProperties", {}).get("speakerNotesObjectId")
    for el in walk(np.get("pageElements")):
        if el["objectId"] == sid:
            return sid, text_of(el.get("shape", {}))
    return sid, ""


def cmd_dump(svc, a):
    p = get(svc, a.pres)
    out = {"title": p.get("title"), "slides": []}
    for i, s in enumerate(p.get("slides", []), 1):
        els = []
        for el in walk(s.get("pageElements")):
            kind = next((k for k in ("shape", "image", "table", "video", "line", "sheetsChart") if k in el), "other")
            item = {"id": el["objectId"], "kind": kind}
            if kind == "shape":
                item["placeholder"] = el["shape"].get("placeholder", {}).get("type")
                item["text"] = text_of(el["shape"])
            if kind == "table":
                item["cells"] = [[text_of(c) for c in r.get("tableCells", [])] for r in el["table"].get("tableRows", [])]
            els.append(item)
        _, notes = notes_shape(s)
        out["slides"].append({"n": i, "id": s["objectId"], "elements": els, "notes": notes})
    print(json.dumps(out, indent=2))


def cmd_replace(svc, a):
    r = batch(svc, a.pres, [{"replaceAllText": {"containsText": {"text": a.find, "matchCase": not a.ignore_case},
                                                  "replaceText": a.replace}}])
    print(f"replaced {r['replies'][0].get('replaceAllText', {}).get('occurrencesChanged', 0)}")


def set_text_reqs(obj, text, has_text=True):
    reqs = [{"deleteText": {"objectId": obj, "textRange": {"type": "ALL"}}}] if has_text else []
    if text:
        reqs.append({"insertText": {"objectId": obj, "insertionIndex": 0, "text": text}})
    return reqs


def cmd_set_text(svc, a):
    batch(svc, a.pres, set_text_reqs(a.object_id, a.text))
    print("ok")


def find_slide(p, ref):
    slides = p["slides"]
    if ref.isdigit():
        return slides[int(ref) - 1]
    return next(s for s in slides if s["objectId"] == ref)


def cmd_notes(svc, a):
    slide = find_slide(get(svc, a.pres), a.slide)
    sid, cur = notes_shape(slide)
    batch(svc, a.pres, set_text_reqs(sid, a.text, bool(cur.strip())))
    print("ok")


def cmd_delete(svc, a):
    batch(svc, a.pres, [{"deleteObject": {"objectId": find_slide(get(svc, a.pres), a.slide)["objectId"]}}])
    print("ok")


def cmd_duplicate(svc, a):
    r = batch(svc, a.pres, [{"duplicateObject": {"objectId": find_slide(get(svc, a.pres), a.slide)["objectId"]}}])
    print(r["replies"][0]["duplicateObject"]["objectId"])


def cmd_move(svc, a):
    s = find_slide(get(svc, a.pres), a.slide)
    batch(svc, a.pres, [{"updateSlidesPosition": {"slideObjectIds": [s["objectId"]], "insertionIndex": a.to - 1}}])
    print("ok")


def cmd_add_slide(svc, a):
    req = {"createSlide": {"slideLayoutReference": {"predefinedLayout": a.layout}}}
    if a.at:
        req["createSlide"]["insertionIndex"] = a.at - 1
    r = batch(svc, a.pres, [req])
    print(r["replies"][0]["createSlide"]["objectId"])


def _upload_temp_image(creds, path):
    """Upload a local image to Drive, share it by link, return (drive, file_id, url)."""
    from googleapiclient.http import MediaFileUpload
    drive = build("drive", "v3", credentials=creds)
    f = drive.files().create(body={"name": Path(path).name}, media_body=MediaFileUpload(path), fields="id").execute()
    drive.permissions().create(fileId=f["id"], body={"type": "anyone", "role": "reader"}).execute()
    return drive, f["id"], f"https://drive.google.com/uc?export=download&id={f['id']}"


def cmd_add_image(svc, a):
    s = find_slide(get(svc, a.pres), a.slide)
    url, drive = a.url, None
    if not re.match(r"https?://", a.url):  # local file -> temporary Drive upload
        if not Path(a.url).is_file():
            sys.exit(f"No such file: {a.url}")
        drive, fid, url = _upload_temp_image(svc._http.credentials, a.url)
    pt = lambda v: {"magnitude": v, "unit": "PT"}
    try:
        r = batch(svc, a.pres, [{"createImage": {"url": url, "elementProperties": {
            "pageObjectId": s["objectId"], "size": {"width": pt(a.w), "height": pt(a.h)},
            "transform": {"scaleX": 1, "scaleY": 1, "translateX": a.x, "translateY": a.y, "unit": "PT"}}}}])
    finally:
        if drive:  # Slides copies the image on insert, so the Drive file is no longer needed
            drive.files().delete(fileId=fid).execute()
    print(r["replies"][0]["createImage"]["objectId"])


def cmd_thumbnail(svc, a):
    import urllib.request
    p = get(svc, a.pres)
    for ref in a.slides:
        s = find_slide(p, ref)
        n = p["slides"].index(s) + 1
        url = svc.presentations().pages().getThumbnail(presentationId=a.pres, pageObjectId=s["objectId"],
                                                       thumbnailProperties_thumbnailSize="MEDIUM").execute()["contentUrl"]
        out = Path(a.out) / f"slide-{n}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, out)
        print(out)


def cmd_batch(svc, a):
    reqs = json.load(sys.stdin if a.file == "-" else open(a.file))
    print(json.dumps(batch(svc, a.pres, reqs["requests"] if isinstance(reqs, dict) else reqs), indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    def c(name, fn, help):
        p = sub.add_parser(name, help=help); p.add_argument("pres", type=pres_id, help="URL or ID")
        p.set_defaults(fn=fn); return p
    c("auth", lambda s, a: print("authenticated"), "run OAuth login")
    c("dump", cmd_dump, "JSON of slides, element ids, text, notes")
    p = c("replace", cmd_replace, "find/replace across deck"); p.add_argument("find"); p.add_argument("replace"); p.add_argument("-i", "--ignore-case", action="store_true")
    p = c("set-text", cmd_set_text, "replace all text in a shape"); p.add_argument("object_id"); p.add_argument("text")
    p = c("notes", cmd_notes, "set speaker notes"); p.add_argument("slide", help="1-based number or slide id"); p.add_argument("text")
    p = c("delete-slide", cmd_delete, "delete slide"); p.add_argument("slide")
    p = c("duplicate-slide", cmd_duplicate, "duplicate slide, prints new id"); p.add_argument("slide")
    p = c("move-slide", cmd_move, "move slide to 1-based position"); p.add_argument("slide"); p.add_argument("to", type=int)
    p = c("add-slide", cmd_add_slide, "add slide"); p.add_argument("--layout", default="TITLE_AND_BODY"); p.add_argument("--at", type=int)
    p = c("add-image", cmd_add_image, "insert image from public URL or local file (points; fits inside w×h keeping aspect)"); p.add_argument("slide"); p.add_argument("url")
    for k, d in (("x", 50), ("y", 50), ("w", 300), ("h", 200)): p.add_argument(f"--{k}", type=float, default=d)
    p = c("thumbnail", cmd_thumbnail, "save PNG previews of slides to verify layout"); p.add_argument("slides", nargs="+"); p.add_argument("--out", default=".")
    p = c("batch", cmd_batch, "raw batchUpdate requests from JSON file or -"); p.add_argument("file")
    a = ap.parse_args()
    try:
        a.fn(service(), a)
    except (RefreshError, HttpError) as e:
        if isinstance(e, HttpError) and e.resp.status != 401:
            if b"SERVICE_DISABLED" in (e.content or b""):
                url = re.search(rb"https://console\.developers\.google\.com/apis/api/[^\s'\"]+", e.content)
                sys.exit("Google Slides API is not enabled for this Google Cloud project. Enable it at:\n  "
                         + (url.group(0).decode() if url else "https://console.cloud.google.com/apis/library/slides.googleapis.com")
                         + "\nthen wait ~1 min and retry.")
            raise
        print("Auth rejected; re-authenticating...", file=sys.stderr)
        a.fn(service(force=True), a)


if __name__ == "__main__":
    main()
