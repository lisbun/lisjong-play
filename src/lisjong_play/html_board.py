"""ブラウザ向けpresentationが共有する、`GuiBoardView`のHTML描画部品。

静的HTML Replay(`replay_html`)とRiichiLab live HTML viewer
(`riichilab_html`)は、同じ`GuiBoardView`をJSONとして受け取り、ここにある
同じCSS / markup / scriptで卓を描く。Tk側の`GuiBoardRenderer`と同じく
「どのsourceから来た盤面か」は知らず、legality / scoring / progressionを
計算しない。

配置はTk版(`table_scene`)と同じ席local座標で、寸法も`TABLE_PROPORTIONS`を
共有する。河牌1枚の幅を表すCSS変数`--u`だけをwindowの大きさから決め、
すべての長さをその倍数で書くため、拡大縮小しても並びは変わらない。

牌画像の参照先だけはpresentationごとに異なる(static fileはdata URI、local
serverは`/tiles/...`)ため、scriptの`createBoardRenderer()`へ
`tileSource(label)`として渡す。未知labelは画像にせずtextで示す。
"""

import base64
import json
from collections.abc import Iterable
from typing import Any

from lisjong_play.gui_model import (
    KAKAN_LABEL,
    RIICHI_ESTABLISHED_LABEL,
    GuiBoardView,
)
from lisjong_play.table_scene import TABLE_PROPORTIONS
from lisjong_play.tile_images import tile_asset_traversable

__all__ = [
    "BOARD_CSS",
    "BOARD_MARKUP",
    "BOARD_SCRIPT",
    "board_tile_labels",
    "script_safe_json",
    "tile_data_uris",
]


def board_tile_labels(board: GuiBoardView) -> Iterable[str]:
    """盤面が参照するcanonical tile labelを列挙する(重複あり)。"""
    yield from board.dora_indicators
    yield from board.hand_tiles
    if board.drawn_tile is not None:
        yield board.drawn_tile
    for seat in board.seats:
        for meld in seat.melds:
            yield from meld.tiles
            if meld.called_tile is not None:
                yield meld.called_tile
        for cell in seat.river:
            yield cell.tile


def tile_data_uris(labels: Iterable[str]) -> dict[str, str]:
    """canonical tile label -> vendored PNGのdata URI。

    未知labelや欠落assetは`TileImageAssetError`のままfail closedする。
    """
    uris: dict[str, str] = {}
    for label in labels:
        data = tile_asset_traversable(label).read_bytes()
        encoded = base64.b64encode(data).decode("ascii")
        uris[label] = f"data:image/png;base64,{encoded}"
    return uris


def script_safe_json(value: Any) -> str:
    """`<script>`内へ置いてもmarkupとして解釈されないJSON文字列。"""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return (
        text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


#: 卓のmarkup。`__HAND_CAPTION__`はpresentationごとの手牌範囲説明。
BOARD_MARKUP = """<section class="felt" aria-label="卓">
    <div id="table" class="board"></div>
    <p class="scope">__HAND_CAPTION__</p>
  </section>"""

BOARD_CSS = """
:root { color-scheme: dark; --background: #10201b; --surface: #18302a;
  --raised: #234339; --outline: #37614f; --text: #eef3ee; --subtle: #a9c4b8;
  --accent: #f2c14e; --accent-text: #2a2110; --felt: #1d5a49;
  --ivory: #fdfaf1; --ivory-side: #d6cdb8; --tile-back: #de922e;
  --tile-back-side: #aa6518; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--background); color: var(--text);
  font-family: "Yu Gothic UI", "Hiragino Sans", "Noto Sans CJK JP", "Meiryo",
    system-ui, sans-serif; }
main { display: grid; grid-template-columns: minmax(0, 1fr) 320px;
  grid-template-areas: "header header" "table info" "controls info" "notes info";
  grid-template-rows: auto auto auto 1fr; gap: 0 12px; max-width: 1500px;
  min-height: 100vh; margin: 0 auto; padding: 0 12px 12px; }
header { grid-area: header; display: flex; gap: 14px; align-items: baseline;
  flex-wrap: wrap; padding: 10px 2px; }
header strong { color: var(--accent); }
.felt { grid-area: table; padding: 6px; border-radius: 10px;
  background: radial-gradient(ellipse at center, transparent 45%, #0008 130%),
    var(--felt); }
.scope { margin: 0; color: var(--subtle); font-size: 11px; text-align: center; }
/* 縦にも収まる最大の幅。--viewer-chromeは卓以外の行が使う高さ。 */
.board { position: relative; container-type: inline-size; margin: 0 auto;
  width: min(100%, (100vh - var(--viewer-chrome, 170px)) * __WIDTH__ / __HEIGHT__);
  min-width: min(100%, 440px); aspect-ratio: __WIDTH__ / __HEIGHT__; }
.board > * { --u: calc(100cqw / __WIDTH__); }
.board .message { position: absolute; inset: 0; display: grid;
  place-items: center; color: var(--subtle); text-align: center; }
.center, .seat { position: absolute; left: 50%;
  top: calc(var(--u) * __CENTER_Y__); }
.center { width: calc(var(--u) * 2 * __CENTER_HALF__);
  height: calc(var(--u) * 2 * __CENTER_HALF__); transform: translate(-50%, -50%);
  background: linear-gradient(#16302a, #0f2420); border: 1px solid #3c6a5b;
  border-radius: calc(var(--u) * 0.35); }
.center > * { position: absolute; left: 0; right: 0; text-align: center;
  line-height: 1; white-space: nowrap; }
.center .round { top: 22%; font-weight: bold; font-size: calc(var(--u) * 0.92); }
.center .detail { top: 37%; color: var(--subtle);
  font-size: calc(var(--u) * 0.46); }
.center .dora { top: 45.5%; display: flex; justify-content: center; }
.center .wall { top: 69%; font-weight: bold; font-size: calc(var(--u) * 0.56); }
/* 席は中心を原点に90度ずつ回す。--dx / --dyは、画面の下がその席の座標で
   どちらになるかを表し、牌の厚みを必ず画面の手前側へ付ける。 */
.seat { width: 0; height: 0; }
.seat > * { position: absolute; }
.pos-bottom, .center { --dx: 0; --dy: 1; }
.pos-right { transform: rotate(-90deg); --dx: -1; --dy: 0; }
.pos-top { transform: rotate(180deg); --dx: 0; --dy: -1; }
.pos-left { transform: rotate(90deg); --dx: 1; --dy: 0; }
.tile { --tw: calc(var(--u) * var(--w)); position: absolute; flex: none;
  width: var(--tw); height: calc(var(--tw) * 1.36);
  border-radius: calc(var(--tw) * 0.12);
  background: var(--ivory); color: #1d1d1b;
  box-shadow: inset 0 0 0 1px #3a2f2055,
    calc(var(--tw) * var(--dx) * 0.08) calc(var(--tw) * var(--dy) * 0.08)
      0 var(--ivory-side),
    calc(var(--tw) * var(--dx) * 0.15) calc(var(--tw) * var(--dy) * 0.15)
      0 var(--tile-back); }
.tile.sideways { width: calc(var(--tw) * 1.36); height: var(--tw); }
.tile img, .tile .tile-text { position: absolute; left: 50%; top: 50%;
  width: calc(var(--tw) * 0.82); transform: translate(-50%, -50%); }
.tile .tile-text { font-size: calc(var(--tw) * 0.42); text-align: center; }
.tile.sideways img, .tile.sideways .tile-text {
  transform: translate(-50%, -50%) rotate(-90deg); }
.tile.face-down { background: var(--tile-back);
  box-shadow: inset 0 0 0 1px #3a2f2055,
    calc(var(--tw) * var(--dx) * 0.15) calc(var(--tw) * var(--dy) * 0.15)
      0 var(--tile-back-side); }
.center .tile { position: relative; }
.tile.tsumogiri { filter: brightness(0.74); }
.tile.called { opacity: 0.38; }
.tile.latest { outline: max(2px, calc(var(--u) * 0.07)) solid var(--accent);
  outline-offset: 1px; }
.tile.same { background: #ffe88c; }
.tile.dora-mark::before { content: ""; position: absolute; left: 50%;
  bottom: calc(100% + 3px); width: max(4px, calc(var(--tw) * 0.16)); aspect-ratio: 1;
  transform: translateX(-50%); border-radius: 50%; background: var(--accent); }
.standing { width: calc(var(--u) * 0.8); height: calc(var(--u) * 0.496);
  border-radius: calc(var(--u) * 0.08); box-shadow: inset 0 0 0 1px #3a2f2077;
  background: linear-gradient(var(--tile-back) 55%, var(--ivory-side) 55%); }
.strip { left: calc(var(--u) * -2.45); top: calc(var(--u) * 2.2);
  width: calc(var(--u) * 4.9); height: calc(var(--u) * 0.78);
  display: flex; align-items: center; gap: calc(var(--u) * 0.22);
  padding: 0 calc(var(--u) * 0.08); border-radius: calc(var(--u) * 0.2);
  background: #21463c; white-space: nowrap; line-height: 1; }
.pos-top .strip { transform: rotate(180deg); }
.strip .wind { display: grid; place-items: center; width: calc(var(--u) * 0.62);
  aspect-ratio: 1; border-radius: calc(var(--u) * 0.14); background: #47705f;
  color: #f3f1e7; font-size: calc(var(--u) * 0.44); font-weight: bold; }
.strip.dealer .wind { background: #c4473c; }
.strip .name { color: var(--subtle); font-size: calc(var(--u) * 0.46); }
.strip .score { flex: 1; text-align: center; font-weight: bold;
  font-size: calc(var(--u) * 0.6); }
.strip.active { background: var(--accent); color: var(--accent-text); }
.strip.active .name { color: inherit; }
.stick { left: calc(var(--u) * -1.8); width: calc(var(--u) * 3.6);
  height: calc(var(--u) * 0.2); border-radius: calc(var(--u) * 0.1);
  background: radial-gradient(circle, #d8322a calc(var(--u) * 0.065),
    #f7f4ea calc(var(--u) * 0.075)); }
.stick.pending { opacity: 0.5; }
.prompt { position: absolute; left: 50%; transform: translate(-50%, -50%);
  padding: calc(var(--u) * 0.22) calc(var(--u) * 0.6); white-space: nowrap;
  border-radius: 99px; background: #0f24209e; line-height: 1.1;
  font-size: calc(var(--u) * 0.56); }
.controls { grid-area: controls; display: flex; gap: 6px; align-items: center;
  flex-wrap: wrap; padding: 10px 0 4px; }
.controls button, .controls select { padding: 7px 12px; font: inherit;
  font-size: 14px; color: var(--text); background: var(--raised);
  border: 1px solid var(--outline); border-radius: 6px; }
.controls button:hover:enabled { background: #2e574a; }
.controls button:disabled { color: #64817a; background: var(--surface); }
.controls .primary { color: var(--accent-text); background: var(--accent);
  font-weight: bold; }
.controls .primary:hover:enabled { background: #ffd675; }
.controls :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.notes { grid-area: notes; }
.position, .legend { margin-top: 4px; font-size: 13px; white-space: pre-wrap; }
.legend { color: var(--subtle); }
.info-box { grid-area: info; display: flex; flex-direction: column;
  max-height: calc(100vh - 60px); padding: 10px 12px; background: var(--surface);
  border-radius: 10px; }
.caption { font-size: 13px; color: var(--accent); margin-bottom: 6px; }
pre { margin: 0; overflow: auto; white-space: pre-wrap; font-family: inherit;
  font-size: 13px; line-height: 1.5; }
@media (max-width: 960px) {
  main { display: block; padding: 0 6px 12px; }
  .info-box { margin-top: 10px; max-height: 320px; }
}
"""

#: `createBoardRenderer(tileSource, riverRowSize)`を定義するscript。
#: 返り値の`render(board, viewpoint)`が`BOARD_MARKUP`の卓を`GuiBoardView`の
#: JSONで描き直す。文字列はすべて`textContent`で挿入し、markupとして解釈
#: しない。長さの単位は河牌1枚の幅で、`(s, t)`は席local座標(本人から見て右、
#: 中央から本人へ向かう外側)である。
BOARD_SCRIPT = """
"use strict";
function createBoardRenderer(tileSource, riverRowSize) {
  const P = __PROPORTIONS__;
  const POSITIONS = ["bottom", "right", "top", "left"];
  const HEIGHT = P.tileAspect;
  const table = document.getElementById("table");

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  const units = (value) => "calc(var(--u) * " + value.toFixed(3) + ")";
  const kindOf = (label) => label.replace(/r$/, "");

  function tile(label, width, options = {}) {
    const node = el("div", "tile");
    node.style.setProperty("--w", width.toFixed(3));
    if (options.sideways) node.classList.add("sideways");
    if (options.state) node.classList.add(options.state);
    if (label === null) {
      node.classList.add("face-down");
      return node;
    }
    node.dataset.kind = kindOf(label);
    const uri = tileSource(label);
    if (uri === undefined) {
      node.append(el("span", "tile-text", label));
      return node;
    }
    const img = el("img");
    img.src = uri;
    img.alt = label;
    img.draggable = false;
    node.append(img);
    node.title = options.title ? label + " " + options.title : label;
    return node;
  }

  // 席local座標へ置く。画面で手前(下)にある部品ほど上へ重ね、奥の牌の厚みを
  // 隠す。
  function put(seat, node, s, t) {
    node.style.left = units(s);
    node.style.top = units(t);
    const down = [t, -s, -t, s][POSITIONS.indexOf(seat.position)];
    node.style.zIndex = String(Math.round((down + 20) * 10));
    seat.box.append(node);
  }

  function addStrip(seat, board) {
    const strip = el("div", "strip");
    if (seat.is_dealer) strip.classList.add("dealer");
    if (board.active_position === seat.position) strip.classList.add("active");
    strip.title = seat.label + (seat.riichi ? " / " + seat.riichi : "");
    strip.append(
      el("span", "wind", seat.wind || "-"),
      el("span", "name", seat.name || seat.label),
      el("span", "score", seat.score.toLocaleString("en-US")));
    seat.box.append(strip);
    if (!seat.riichi) return;
    const stick = el("div", "stick");
    // 宣言中(成立前)は薄く出し、成立した立直棒と区別する。
    if (seat.riichi !== P.riichiEstablished) stick.classList.add("pending");
    stick.style.top = units(P.centerHalf + P.stickGap / 2 - 0.1);
    seat.box.append(stick);
  }

  function addRiver(seat) {
    for (let row = 0; row < P.riverRows; row += 1) {
      const first = row * riverRowSize;
      const cells = seat.river.slice(first,
        row < P.riverRows - 1 ? first + riverRowSize : undefined);
      const advance = cells.map((c) => (c.is_riichi_declaration ? HEIGHT : 1));
      // 最終列は6枚を超えて伸びる。隣席へ届く前に牌を重ねて詰める。
      const limit = P.seatEdge + 2.6;
      const length = advance.reduce((sum, value) => sum + value, 0);
      const final = advance[advance.length - 1];
      const squeeze = length > limit ? (limit - final) / (length - final) : 1;
      let s = -riverRowSize / 2;
      cells.forEach((cell, index) => {
        const notes = [];
        if (cell.is_tsumogiri) notes.push("ツモ切り");
        if (cell.is_riichi_declaration) notes.push("立直宣言牌");
        let state = cell.is_tsumogiri ? "tsumogiri" : "";
        if (cell.called_by !== null) {
          state = "called";
          notes.push(cell.called_by + "が鳴いた牌");
        }
        const node = tile(cell.tile, 1, {
          sideways: cell.is_riichi_declaration, state, title: notes.join(" / "),
        });
        if (cell.is_latest && cell.called_by === null) node.classList.add("latest");
        put(seat, node, s, P.centerHalf + P.stickGap + row * P.rowPitch);
        s += advance[index] * squeeze;
      });
    }
  }

  // 副露1組。鳴いた牌を横に倒し、その位置で誰から鳴いたかを示す(左端=上家、
  // 中=対面、右端=下家)。加槓で加えた牌は横の牌へ重ね、暗槓は両端を伏せる。
  function meldCells(meld, seat, seats) {
    let labels = meld.tiles.slice();
    if (meld.from_seat === null || meld.called_tile === null) {
      // 赤牌は並び順の最後にあるので、内側へ移して見えるようにする。
      if (labels.length === 4) labels = [null, labels[0], labels[3], null];
      return {
        cells: labels.map((label, index) => ({ s: index, inward: 0, label })),
        length: labels.length,
      };
    }
    labels.splice(labels.indexOf(meld.called_tile), 1);
    let added = null;
    if (meld.type_label === P.kakan) {
      // どの牌を加えたか分からないときは、赤牌を元のポンの側へ置く。
      added = meld.added_tile === null ? labels[0] : meld.added_tile;
      labels.splice(labels.indexOf(added), 1);
    }
    const source = seats.find((other) => other.name === meld.from_seat);
    const relative = source === undefined ? 0
      : (POSITIONS.indexOf(source.position)
        - POSITIONS.indexOf(seat.position) + 4) % 4;
    const slot = { 1: labels.length, 2: 1, 3: 0 }[relative];
    if (slot === undefined) {
      throw new Error("unknown meld source: " + meld.from_seat);
    }
    labels.splice(slot, 0, meld.called_tile);
    const cells = [];
    let s = 0;
    labels.forEach((label, index) => {
      const sideways = index === slot;
      cells.push({ s, inward: 0, label, sideways });
      if (sideways && added !== null) {
        cells.push({ s, inward: 1, label: added, sideways });
      }
      s += sideways ? HEIGHT : 1;
    });
    return { cells, length: s };
  }

  const MELD_GAP = 0.18;
  const meldGroups = (seat, seats) =>
    seat.melds.map((meld) => ({ meld, ...meldCells(meld, seat, seats) }));
  const meldLength = (groups) => groups.reduce(
    (sum, group) => sum + group.length, MELD_GAP * Math.max(0, groups.length - 1));

  // 最初の副露ほど右端(卓の角)へ置く。outerは副露の外側の辺。
  function addMelds(seat, groups, end, outer, width) {
    let cursor = end;
    for (const group of groups) {
      const origin = cursor - group.length * width;
      const title = group.meld.from_seat === null
        ? group.meld.type_label
        : group.meld.type_label + " (" + group.meld.from_seat + "から)";
      for (const cell of group.cells) {
        const outward = (cell.sideways ? 1 : HEIGHT) * width;
        const node = tile(cell.label, width, { sideways: cell.sideways, title });
        put(seat, node, origin + cell.s * width,
          outer - outward - cell.inward * width);
      }
      cursor = origin - MELD_GAP * width;
    }
  }

  // 手牌の(牌幅単位の位置, label)。ツモ牌だけ少し離す。
  function handCells(board) {
    const cells = board.hand_tiles.map((label, index) => [index, label]);
    if (board.drawn_tile !== null) {
      cells.push([board.hand_tiles.length + 0.35, board.drawn_tile]);
    }
    return cells;
  }

  const concealedCount = (seat) =>
    Math.max(0, P.fullHand - 3 * seat.melds.length);

  // 手牌の見える席だけを表向きに並べる。ほかの席は副露の数から決まる枚数の
  // 伏せ牌だけを置く。
  function addFarHand(seat, seats, board, largeHand) {
    const open = board.hand_position === seat.position;
    const small = P.smallTile;
    const width = open ? P.openHandTile : small;
    const start = -P.fullHand * width / 2;
    const concealed = concealedCount(seat);
    const used = concealed * width + (open ? 1.35 * width : 0);
    // 左席の副露は下へ伸びる。手前の手牌へ届かない位置で止める。
    const end = largeHand && seat.position === "left"
      ? P.riverEnd + P.actionRow - 0.4 : P.seatEdge;
    const groups = meldGroups(seat, seats);
    const limit = end - (start + used) - 0.2 * small;
    addMelds(seat, groups, end, P.seatEdge - P.tileDepth * small,
      groups.length ? Math.min(small, limit / meldLength(groups)) : small);
    if (!open) {
      const t = P.handStart + (P.seatBand - 0.496) / 2;
      for (let index = 0; index < concealed; index += 1) {
        put(seat, el("div", "standing"), start + index * small, t);
      }
      return;
    }
    const t = P.seatEdge - (HEIGHT + P.tileDepth) * width;
    for (const [offset, label] of handCells(board)) {
      put(seat, tile(label, width), start + offset * width, t);
    }
  }

  function addNearHand(seat, seats, board) {
    const groups = meldGroups(seat, seats);
    const scale = 0.8;
    const slots = Math.max(concealedCount(seat), board.hand_tiles.length) + 1.75;
    const available = P.width - 0.8;
    const width = Math.min(P.handWidth, available / (P.fullHand + 1.45),
      available / (slots + (groups.length ? meldLength(groups) * scale : 0)
        - (groups.length ? 0 : 0.4)));
    const span = (P.fullHand + 1.35) * width;
    let left = -span / 2;
    const t = P.riverEnd + P.actionRow + P.handLift;
    if (groups.length) {
      const needed = meldLength(groups) * width * scale;
      const right = Math.min(available / 2,
        Math.max(left + span, left + slots * width + needed));
      // 副露が卓の右端で止まるときは、手牌の側を左へ寄せて空ける。
      left = Math.min(left, right - needed - slots * width);
      addMelds(seat, groups, right,
        t + (HEIGHT + P.tileDepth * (1 - scale)) * width, width * scale);
    }
    for (const [offset, label] of handCells(board)) {
      const node = tile(label, width);
      node.classList.add("own");
      if (label !== kindOf(label) || board.dora_tiles.includes(label)) {
        node.classList.add("dora-mark");
      }
      put(seat, node, left + offset * width, t);
    }
  }

  function centerBlock(board) {
    const center = el("div", "center");
    center.append(el("div", "round", board.round_name || board.round_label));
    center.append(el("div", "detail", board.round_name
      ? board.honba + "本場  供託 " + board.riichi_sticks
      : board.center_detail));
    // 王牌の表示牌5枚分。まだ公開されていない位置は裏向きで示す。
    const dora = el("div", "dora");
    const slots = Math.max(P.doraSlots, board.dora_indicators.length);
    for (let index = 0; index < slots; index += 1) {
      const label = board.dora_indicators[index];
      dora.append(tile(label === undefined ? null : label, 0.78,
        { title: "ドラ表示牌" }));
    }
    center.append(dora);
    if (board.live_wall_remaining !== null) {
      center.append(el("div", "wall", "残り " + board.live_wall_remaining));
    }
    return center;
  }

  // 指定した固定席が手前に来るよう、席の並びだけを回す。手牌の持ち主は
  // 変わらない。
  function orient(board, name) {
    const anchor = board.seats.find((seat) => seat.name === name);
    if (anchor === undefined) throw new Error("unknown seat: " + name);
    const offset = POSITIONS.indexOf(anchor.position);
    const turned = (position) => (position === null ? null
      : POSITIONS[(POSITIONS.indexOf(position) - offset + 4) % 4]);
    return {
      ...board,
      seats: board.seats.map(
        (seat) => ({ ...seat, position: turned(seat.position) })),
      hand_position: turned(board.hand_position),
      active_position: turned(board.active_position),
    };
  }

  // viewpointがnullなら、手牌の持ち主を手前に大きく置く。
  function render(source, viewpoint = null) {
    const board = viewpoint === null ? source : orient(source, viewpoint);
    const largeHand = viewpoint === null && board.hand_position === "bottom";
    const seats = board.seats.map((seat) => (
      { ...seat, box: el("div", "seat pos-" + seat.position) }));
    for (const seat of seats) {
      addRiver(seat);
      if (largeHand && seat.position === "bottom") addNearHand(seat, seats, board);
      else addFarHand(seat, seats, board, largeHand);
      addStrip(seat, board);
    }
    const prompt = el("div", "prompt", board.decision_label);
    prompt.style.top = units(P.centerY + (largeHand
      ? P.riverEnd + 0.14 + (P.actionRow - 0.24) / 2 : P.seatEdge + 1.1));
    table.replaceChildren(
      centerBlock(board), ...seats.map((seat) => seat.box), prompt);
  }

  function showMessage(text) {
    table.replaceChildren(el("div", "message", text));
  }

  // 牌へcursorを合わせると、場に見えている同じ種類の牌を強調する。
  function emphasize(kind) {
    for (const node of table.querySelectorAll(".tile")) {
      node.classList.toggle("same", kind !== undefined
        && node.dataset.kind === kind && !node.classList.contains("own"));
    }
  }
  table.addEventListener("pointerover", (event) => {
    const node = event.target.closest(".tile");
    emphasize(node === null ? undefined : node.dataset.kind);
  });
  table.addEventListener("pointerleave", () => emphasize(undefined));

  return { el, render, showMessage };
}
"""

for _name, _key in (
    ("__WIDTH__", "width"),
    ("__HEIGHT__", "height"),
    ("__CENTER_Y__", "centerY"),
    ("__CENTER_HALF__", "centerHalf"),
):
    BOARD_CSS = BOARD_CSS.replace(_name, f"{TABLE_PROPORTIONS[_key]:g}")
BOARD_SCRIPT = BOARD_SCRIPT.replace(
    "__PROPORTIONS__",
    script_safe_json(
        {
            **TABLE_PROPORTIONS,
            "riichiEstablished": RIICHI_ESTABLISHED_LABEL,
            "kakan": KAKAN_LABEL,
        }
    ),
)
