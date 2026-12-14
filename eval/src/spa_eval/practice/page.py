"""A network-isolated SPA browser session and a separately graded submission log."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import BrowserContext, Route
from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.builtin.browser import browser_tools

from spa_eval.practice import Exercise, layout

_ORIGIN = "http://127.0.0.1"
_PAGE = """<!doctype html><meta charset=utf-8><title>Practice desk</title>
<style>body {font:20px system-ui; margin:40px} button,input{font:inherit;margin:8px}
[role=option]{cursor:pointer;padding:5px} tr {height:60px}</style>
<label>Destination <input role="combobox" aria-controls="options" aria-expanded="false"></label>
<div id="options" role="listbox"></div>
<table></table><output></output>
<form><button type="button" disabled id="other">Refresh totals</button></form>
<script>
const input=document.querySelector('input'), options=document.querySelector('#options');
const destinations=DESTINATIONS, items=ITEMS;
let timer, chosen=null;
for (const item of items) {
  const row=document.querySelector('table').insertRow();
  row.insertCell().textContent=item;
  const button=document.createElement('button');
  button.textContent='Assign'; button.disabled=true;
  button.onclick=async () => {
    const res=await fetch('/commit', {method:'POST', body:JSON.stringify([item,chosen])});
    document.querySelector('output').textContent=await res.text();
  };
  row.insertCell().append(button);
}
function pick(name) {
  chosen=name;
  document.querySelectorAll('table button').forEach(b=>b.disabled=!chosen);
  options.replaceChildren();
  input.setAttribute('aria-expanded','false');
}
input.oninput=()=>{
  clearTimeout(timer); pick(null); input.setAttribute('aria-expanded','true');
  timer=setTimeout(()=>{
    for (const name of destinations) {
      const option=document.createElement('div');
      option.setAttribute('role','option'); option.textContent=name;
      option.onclick=()=>{
        document.getElementById('other').disabled=false;
        if (STICKS) {input.value=name; pick(name);} else pick(null);
      };
      options.append(option);
    }
  }, DELAY);
};
</script>"""


@contextmanager
def page(seed: int, *, sticks: bool = True, vision: bool = False) -> Iterator[Exercise]:
    """No listening port. Playwright fulfills the two allowed requests in memory."""
    names = layout(seed)
    items = [f"Parcel {seed % 41 + i}" for i in range(2)]
    wanted = [items[(seed // 3) % 2], names[(seed // 4) % 3]]
    committed: list[list[str]] = []
    html = (
        _PAGE.replace("DESTINATIONS", json.dumps(names))
        .replace("ITEMS", json.dumps(items))
        .replace("STICKS", json.dumps(sticks))
        .replace("DELAY", str(100 + seed % 850))
    )

    def route(request: Route) -> None:
        req = request.request
        if req.url == _ORIGIN + "/" and req.method == "GET":
            request.fulfill(content_type="text/html", body=html)
        elif req.url == _ORIGIN + "/commit" and req.method == "POST":
            record = json.loads(req.post_data or "null")
            committed.append(record)
            request.fulfill(content_type="text/plain", body=f"Assigned {record[0]} to {record[1]}")
        else:
            request.abort()

    with TemporaryDirectory() as folder:
        session = BrowserSession(Path(folder) / "profile", headless=True)
        try:
            tools = browser_tools(session, list, list, vision=lambda: vision)

            def prepare(ctx: BrowserContext) -> None:
                ctx.route("**/*", route)
                session.page().goto(_ORIGIN + "/")

            session.call(prepare)
            allowed = {
                "browser_read",
                "browser_click",
                "browser_fill",
                "browser_type",
                "browser_scroll",
            }
            yield Exercise(
                f"Assign {wanted[0]} to {wanted[1]} exactly once.",
                tuple(t for t in tools if t.name in allowed),
                lambda: committed == [wanted],
            )
        finally:
            session.close()
