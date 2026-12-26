"""RiichiLab対局のレビュー記録を、単一ファイルのHTMLへ書き出す(Issue #60)。

卓の描画は`html_board`を、書き出しは`replay_html`を再利用する。HTMLは外部resourceを
参照しない。他家の手牌は盤面へ混ぜず、利用者が操作した判断でだけ表示する。
"""

import argparse
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from lisjong_play.html_board import (
    BOARD_CSS,
    BOARD_MARKUP,
    BOARD_SCRIPT,
    board_tile_labels,
    script_safe_json,
    tile_data_uris,
)
from lisjong_play.replay_html import ReplayHtmlOutputError, write_replay_html
from lisjong_play.review_source import (
    AGREEMENT_LABELS,
    CATEGORY_LABELS,
    ReviewLoadError,
    ReviewTimeline,
    load_review_timeline,
)
from lisjong_play.table_scene import RIVER_ROW_SIZE
from lisjong_play.tile_images import TileImageAssetError

PAYLOAD_ELEMENT_ID = "review-data"
#: 共有の盤面投影は立直宣言牌の位置を持たないため、横向きの凡例は出さない。
_RIVER_LEGEND = (
    "灰色の牌 = ツモ切り / 薄い牌 = 鳴かれた牌 / 枠 = 直前の打牌"
    "（立直宣言牌の位置は示しません）"
)


def collect_tile_labels(timeline: ReviewTimeline) -> tuple[str, ...]:
    """HTMLが画像で示す牌のlabelをsortして返す。"""
    labels: set[str] = set()
    for frame in timeline.frames:
        labels.update(board_tile_labels(frame.board))
        for hand in frame.other_hands:
            labels.update(hand.tiles)
        for efficiency in (frame.actual_efficiency, frame.policy_efficiency):
            if efficiency is not None:
                labels.update(item.tile for item in efficiency.effective_tiles)
    return tuple(sorted(labels))


def build_review_payload(timeline: ReviewTimeline) -> dict[str, Any]:
    return {
        **asdict(timeline),
        "categories": CATEGORY_LABELS,
        "agreements": AGREEMENT_LABELS,
        "river_legend": _RIVER_LEGEND,
        "river_row_size": RIVER_ROW_SIZE,
    }


def render_review_html(timeline: ReviewTimeline) -> str:
    """外部resourceを参照しない単一HTML文字列を生成する。"""
    payload = build_review_payload(timeline)
    payload["tiles"] = tile_data_uris(collect_tile_labels(timeline))
    return (
        _HTML_TEMPLATE.replace("__BOARD__", BOARD_MARKUP)
        .replace("__HAND_CAPTION__", "対象席の手牌（その時点で見えていた情報だけ）")
        .replace("__CSS__", BOARD_CSS + _CSS)
        .replace("__SCRIPT__", BOARD_SCRIPT + _SCRIPT)
        .replace("__PAYLOAD_ID__", PAYLOAD_ELEMENT_ID)
        .replace("__PAYLOAD__", script_safe_json(payload))
    )


def default_output_path(record_path: str | Path) -> Path:
    """記録と同じ場所に置く。実対局の記録はGitの外にあり、HTMLも外へ保つ。"""
    return Path(record_path).with_suffix(".html")


def _require_other_file(record_path: Path, output: Path) -> None:
    """出力先が入力の記録自身なら、--overwriteがあっても拒否する。

    記録は再生成に費用がかかる原本なので、出力の置き換えの許可とは分ける。
    `samefile`は相対path、symlink、hard link、大文字小文字の違いも同じfileと見る。
    """
    if record_path.exists() and output.exists() and output.samefile(record_path):
        raise ReplayHtmlOutputError(
            f"出力先が入力のレビュー記録と同じfileです(-oで別の出力先を指定してください): {output}"
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lisjong-play-review-html",
        description=(
            "lisjong-arenaのRiichiLabレビュー記録を、ブラウザで開ける"
            "単一ファイルのHTMLへ書き出します。"
        ),
    )
    parser.add_argument("path", help="レビュー記録のJSON file")
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="出力HTML file (省略時は記録と同じ場所の <記録名>.html)",
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="既存の出力fileを置き換えます"
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    writer: Callable[[str], None] = print,
    timeline_loader: Callable[[str], ReviewTimeline] = load_review_timeline,
) -> int:
    args = _parser().parse_args(argv)
    output = (
        default_output_path(args.path) if args.output is None else Path(args.output)
    )
    try:
        _require_other_file(Path(args.path), output)
        html = render_review_html(timeline_loader(args.path))
        write_replay_html(html, output, overwrite=args.overwrite)
    except ReviewLoadError as error:
        writer(f"レビュー記録を読み込めませんでした: {error}")
        return 1
    except TileImageAssetError as error:
        writer(f"牌画像を解決できませんでした: {error}")
        return 1
    except (ReplayHtmlOutputError, OSError) as error:
        writer(f"HTMLを書き出せませんでした: {error}")
        return 1
    writer(f"レビューHTMLを書き出しました: {output}")
    return 0


_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>lisjong 対局レビュー</title>
<style>__CSS__</style>
</head>
<body>
<main>
  <header>
    <strong>lisjong 対局レビュー</strong>
    <span id="position" aria-live="polite"></span>
  </header>
  __BOARD__
  <nav class="controls">
    <button type="button" data-nav="previous_round">前の局</button>
    <button type="button" data-nav="previous">前の判断</button>
    <button type="button" data-nav="next" class="primary">次の判断</button>
    <button type="button" data-nav="next_round">次の局</button>
    <fieldset id="categories"><legend>手の種類</legend></fieldset>
    <label>参考AIとの関係 <select id="agreement">
      <option value="">すべて</option></select></label>
    <label><input type="checkbox" id="deal-in"> 放銃局だけ</label>
  </nav>
  <div class="notes">
    <div id="matches" class="position"></div>
    <div id="legend" class="legend"></div>
    <div class="legend">種類は、実際の手か参考AIの手のどちらかが当てはまれば表示します。</div>
    <div class="legend">← → 判断 / PageUp PageDown 局 / O 他家の手牌</div>
  </div>
  <aside class="info-box">
    <section>
      <div class="caption">この判断</div>
      <div id="comparison"></div>
      <button type="button" id="reveal" aria-expanded="false"
        aria-controls="other-hands"></button>
      <div id="other-hands" hidden></div>
    </section>
    <section><div class="caption">要約</div><pre id="summary"></pre></section>
    <section><div class="caption">局の収支</div><div id="rounds"></div></section>
    <details><summary>この局の結果</summary><pre id="round-detail"></pre></details>
    <details><summary id="different-caption"></summary>
      <div id="different"></div></details>
    <section><div class="caption">出典とライセンス</div>
      <pre id="source"></pre></section>
  </aside>
</main>
<script type="application/json" id="__PAYLOAD_ID__">__PAYLOAD__</script>
<script>__SCRIPT__</script>
</body>
</html>
"""

_CSS = """
:root { --viewer-chrome: 230px; }
main { grid-template-columns: minmax(0, 1fr) 380px; }
.info-box { overflow: auto; gap: 14px; }
.info-box > * { flex: none; }
.info-box pre { overflow-wrap: anywhere; }
.info-box button { font: inherit; font-size: 13px; color: var(--text);
  background: var(--raised); border: 1px solid var(--outline);
  border-radius: 6px; padding: 6px 10px; }
.info-box button:hover { background: #2e574a; }
.info-box button:focus-visible, summary:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 1px; }
.info-box button.row { display: flex; gap: 8px; width: 100%; margin-top: 4px;
  text-align: left; }
.row span:first-child { flex: 1; }
.info-box button.row.current { border-color: var(--accent); }
.info-box button.row:disabled { color: var(--subtle); background: none; }
summary { cursor: pointer; font-size: 13px; color: var(--accent); }
.choice { padding: 6px 0; border-top: 1px solid var(--outline);
  font-size: 13px; line-height: 1.6; }
.choice b { font-size: 15px; }
.tiles { display: flex; flex-wrap: wrap; gap: 3px; margin: 3px 0 6px; }
.tiles > span { display: inline-flex; flex-direction: column; align-items: center;
  font-size: 11px; color: var(--subtle); }
.tiles img { width: 24px; padding: 2px; border-radius: 3px;
  background: var(--ivory); }
#comparison { font-size: 13px; margin-bottom: 8px; }
#other-hands { margin-top: 8px; font-size: 13px; }
@media (max-width: 960px) { .info-box { max-height: none; } }
.controls fieldset { display: flex; flex-wrap: wrap; gap: 4px 10px; margin: 0;
  padding: 2px 10px 5px; border: 1px solid var(--outline); border-radius: 6px; }
.controls legend, .controls label { font-size: 13px; }
"""

_SCRIPT = """
(() => {
  const data = JSON.parse(
    document.getElementById("__PAYLOAD_ID__").textContent);
  const frames = data.frames;
  const byId = (id) => document.getElementById(id);
  const board = createBoardRenderer(
    (label) => data.tiles[label], data.river_row_size);
  const el = board.el;
  let index = 0;
  let revealed = false;

  function matches(frame) {
    const agreement = byId("agreement").value;
    return frame.categories.some((key) => byId("category-" + key).checked)
      && (agreement === "" || frame.agreement === agreement)
      && (!byId("deal-in").checked || data.rounds[frame.round_index].is_deal_in);
  }

  const targets = {
    previous: () => frames.findLast((f) => f.index < index && matches(f)),
    next: () => frames.find((f) => f.index > index && matches(f)),
    // 局の途中なら、まずその局の最初の判断へ戻る。
    previous_round: () => {
      const earlier = targets.previous();
      return earlier && frames.find(
        (f) => f.round_index === earlier.round_index && matches(f));
    },
    next_round: () => frames.find(
      (f) => f.round_index > frames[index].round_index && matches(f)),
  };

  function tileRow(items) {
    const row = el("div", "tiles");
    for (const item of items) {
      const cell = el("span");
      const image = el("img");
      image.src = data.tiles[item.tile];
      image.alt = item.tile;
      cell.append(image);
      if (item.remaining !== undefined) {
        cell.append(el("span", "", item.remaining + "枚"));
      }
      row.append(cell);
    }
    return row;
  }

  function choice(caption, text, efficiency) {
    const block = el("div", "choice", caption + ": ");
    block.append(el("b", "", text));
    if (efficiency !== null) {
      block.append(el("div", "", "打牌後 " + efficiency.shanten_text
        + " / 受入 " + efficiency.ukeire_count + "枚"));
      block.append(tileRow(efficiency.effective_tiles));
    }
    return block;
  }

  function renderOtherHands() {
    const button = byId("reveal");
    button.textContent = revealed ? "他家の手牌を隠す"
      : "他家の手牌を表示する（対局後に分かる情報）";
    button.setAttribute("aria-expanded", String(revealed));
    const box = byId("other-hands");
    box.hidden = !revealed;
    box.replaceChildren();
    if (!revealed) return;
    for (const hand of frames[index].other_hands) {
      box.append(el("div", "", hand.seat),
        tileRow(hand.tiles.map((tile) => ({ tile }))));
    }
  }

  function render() {
    const frame = frames[index];
    const round = data.rounds[frame.round_index];
    board.render(frame.board, null);
    byId("position").textContent = round.label + " / 判断 "
      + (index + 1) + "/" + frames.length
      + (matches(frame) ? "" : "（絞り込みの対象外）");
    byId("matches").textContent = "絞り込みの対象: "
      + frames.filter(matches).length + "件";
    byId("comparison").replaceChildren(
      el("div", "choice", "参考AIとの関係: " + frame.agreement_text),
      el("div", "", "判断前: " + frame.current_shanten_text),
      choice("実際の手", frame.actual_text, frame.actual_efficiency),
      choice("参考AIの手", frame.policy_text, frame.policy_efficiency));
    if (frame.difference_text) {
      byId("comparison").append(el("pre", "", frame.difference_text));
    }
    renderOtherHands();
    byId("round-detail").textContent = round.label + "\\n" + round.detail_text;
    for (const row of document.querySelectorAll(".row")) {
      row.classList.toggle("current",
        row.dataset.round === String(frame.round_index)
        || row.dataset.frame === String(index));
    }
    for (const button of document.querySelectorAll("[data-nav]")) {
      button.disabled = targets[button.dataset.nav]() === undefined;
    }
  }

  function moveTo(target) {
    index = target;
    // 次の判断で答えが先に見えないよう、移動するたびに隠す。
    revealed = false;
    render();
  }

  function navigate(name) {
    const target = targets[name]();
    if (target !== undefined) moveTo(target.index);
  }

  function toggleReveal() {
    revealed = !revealed;
    renderOtherHands();
  }

  function rowButton(texts, target) {
    const button = el("button", "row");
    button.type = "button";
    button.append(...texts.map((text) => el("span", "", text)));
    button.disabled = target === null;
    button.addEventListener("click", () => moveTo(target));
    return button;
  }

  for (const [key, label] of Object.entries(data.categories)) {
    const box = el("input");
    box.type = "checkbox";
    box.id = "category-" + key;
    box.checked = true;
    const wrapper = el("label");
    wrapper.append(box, " " + label);
    byId("categories").append(wrapper);
  }
  for (const [key, label] of Object.entries(data.agreements)) {
    const option = el("option", "", label);
    option.value = key;
    byId("agreement").append(option);
  }
  byId("summary").textContent = data.summary_text;
  byId("source").textContent = data.source_text;
  byId("legend").textContent = data.river_legend;
  for (const round of data.rounds) {
    const row = rowButton([round.label, round.result_label, round.delta_text],
      round.first_frame_index);
    row.dataset.round = String(round.index);
    byId("rounds").append(row);
  }
  const different = frames.filter((frame) => frame.agreement === "different");
  byId("different-caption").textContent =
    "参考AIと別の手の一覧（" + different.length + "件）";
  for (const frame of different) {
    const row = rowButton([data.rounds[frame.round_index].label + " 判断"
      + (frame.index + 1) + "\\u3000実際: " + frame.actual_text
      + "\\u3000参考AI: " + frame.policy_text], frame.index);
    row.dataset.frame = String(frame.index);
    byId("different").append(row);
  }

  for (const button of document.querySelectorAll("[data-nav]")) {
    button.addEventListener("click", () => navigate(button.dataset.nav));
  }
  byId("reveal").addEventListener("click", toggleReveal);
  for (const field of document.querySelectorAll(
    ".controls input, .controls select")) {
    field.addEventListener("change", () => {
      const following = matches(frames[index]) ? undefined
        : targets.next() || targets.previous();
      if (following === undefined) render();
      else moveTo(following.index);
    });
  }
  document.addEventListener("keydown", (event) => {
    if (event.target instanceof HTMLSelectElement) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const keys = { ArrowLeft: "previous", ArrowRight: "next",
      PageUp: "previous_round", PageDown: "next_round" };
    if (keys[event.key] !== undefined) {
      event.preventDefault();
      navigate(keys[event.key]);
    } else if (event.key.toLowerCase() === "o") {
      toggleReveal();
    }
  });
  render();
})();
"""

if __name__ == "__main__":
    raise SystemExit(main())
