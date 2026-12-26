# Architecture

`lisjong-play` is the human-facing play and presentation consumer for the lisjong ecosystem.

This document describes **current responsibility and stable presentation boundaries**. Historical implementation sequence belongs in GitHub Issues / PRs rather than being repeated here.

## Responsibility

`lisjong-play` owns:

- Human-facing CLI / GUI presentation
- Human input and action-selection UX
- presentation-only confirmation / navigation
- the minimum session orchestration required by its concrete consumers
- Replay Viewer presentation over supported Arena records
- live AI-only Spectator presentation over public engine contracts

It does not own:

- Mahjong rules, legality, scoring, settlement, or match progression
- AI Policy semantics
- Arena record schemas
- training / evaluation semantics

Owner relationships:

```text
lisjong-engine
    game / round / turn truth
    legal ActionDescriptor values
    scoring / settlement / progression

lisjong
    AI Policy semantics

lisjong-arena
    first-party Policy bridge
    durable local game record + strict loader

lisjong-play
    Human interaction / presentation
    replay presentation
    live spectator presentation
```

## Current presentation surfaces

```text
Human Play CLI          implemented
Human Play GUI          implemented
Replay Viewer           implemented
Spectator GUI           implemented
RiichiLab live viewer   implemented (Tk and browser)
RiichiLab game review   implemented (static HTML)
```

The four GUI surfaces are distinct presentation **sources** over one shared board presentation:

```text
Human Play GUI
    human seat + AI seats

Replay Viewer
    durable record -> playback

Spectator GUI
    live AI x4 -> presentation

RiichiLab live viewer
    live RiichiLab ranked (via lisjong-arena) -> presentation
```

They share presentation code where the required facts are equivalent. The existence of multiple consumers does **not** imply a project-wide canonical viewer state, event bus, or generic frontend framework.

## Human decision boundary

CLI and GUI Human decisions use the engine public boundary directly:

```text
SeatObservation
+
tuple[ActionDescriptor, ...]
        |
        v
Human UI selector
        |
        v
original selected ActionDescriptor
```

Human choice does not pass through `PolicyInput`, `DecisionContext`, `InternalAction`, or `execute_policy()`.

The UI does not recalculate legal actions or construct replacement actions. The selected result is one of the engine-provided `ActionDescriptor` instances.

### Tk thread bridge

The Human GUI preserves the synchronous engine contract with a narrow thread bridge:

```text
Tk main thread                         engine worker
---------------                        -------------
render GuiBoardView  <--- request ---  SeatObservation + options
button selection      --- reply ---->  original ActionDescriptor
round result          <--- delivery -- RoundCompletionFact
next-round button     --- confirm ---> callback returns
```

Only the main thread touches Tk widgets. Window close releases a pending Human decision or round confirmation. This is a concrete Tk boundary, not a generic asynchronous frontend protocol.

### Showing AI turns one at a time

The engine is never slowed down for presentation. The worker keeps publishing events, and the Tk side queues them and shows them at the selected pace.

```text
ordered RoundProgressFact -> build_gui_progress() -> interim board, short hold
SeatObservation           -> build_gui_board_view() -> authoritative board
```

`gui_progress` applies one delivered progress fact to the last shown board so that a discard, call, or riichi is visible when it happens. The interim board is presentation only. The next `SeatObservation` always replaces it, and a fact that does not fit the shown board is left for that snapshot instead of being guessed. Past actions are never inferred by diffing snapshots.

Actions before your first decision of a round arrive before any board to show them on. The GUI holds them until that first `SeatObservation`, takes exactly those delivered facts back off it, and plays them forward from there. If replaying them does not lead back to the same observation, that observation is shown as it is. The opening board does not state the remaining wall, because the facts do not say how many tiles were drawn. If the round ends before that first observation, those actions appear only in the text record.

A kakan is delivered as four tiles without saying which one was added. The added tile is known only from ordered facts: the earlier pon and the confirmed kan in Human Play and Spectator (`AddedTileTracker`), or the recorded choice in Replay. The RiichiLab tables do not track it, and there a red five is kept with the original pon.

An unexpected error while showing an event ends that match with an error message and returns to the start screen. The window keeps working, and the traceback goes to standard error.

A reaction whose only legal action is Pass is answered as soon as it arrives, before its turn on screen. The optional automatic answers (`AutomationSettings`) choose only among the engine-provided options: Pass when every other option is a call on another seat's discard, and tsumogiri when it is the only legal action. An option that wins the round disables both.

### Human result presentation

Round completion presentation consumes `lisjong-engine.round_completion.RoundCompletionFact` as the player-safe authority. `lisjong-play` does not inspect private `CompletedRound` / `RoundState`, recalculate scoring or dora, infer hidden information, or choose among scoring interpretations.

Same-process Human round history remains a separate player-safe engine-owned evidence boundary; it is not a persisted replay format or AI decision trace.

## AI seat boundary

AI seats use real `lisjong.Policy` implementations. Each AI seat receives an independent Policy instance. The current implementation reuses the first-party Policy bridge from `lisjong-arena`; conversion / mapping semantics are not copied into `lisjong-play`.

Current Human Play exposes `minimal`, `combined`, and `yakuhai-call` opponent selections. Policy strength or promotion status remains owned outside this repository.

## Shared board presentation

`GuiBoardRenderer` is the shared board-rendering boundary for all four sources.

```text
Human live source ────────┐
Replay source ─────────────┼─> GuiBoardRenderer -> Tk board / tile images
Local Spectator source ────┤
RiichiLab live source ──────┘
```

Every source produces the same `GuiBoardView`; the renderer does not know which source produced it. Rivers, melds, riichi state, scores, round metadata, and dora indicators are drawn once, in one place.

The renderer is split so that the layout can be checked without a display:

```text
GuiBoardView + GuiActionView values
        v
table_scene     Tk-free layout: positioned tiles, panels, text, click areas
        v
gui_board       draws the scene on one Tk canvas; reports the chosen option index
tile_art        Tk-free pixel composition of tile and panel images
gui_shell       window, colors, toolbar, side panel, and shortcuts shared by the Tk apps
overlay_scene   Human Play start / result / help screens on top of the table
```

Click areas exist only for the `GuiActionView` values passed in, so a source that passes none, or has no selection callback, cannot act on the game. An unknown tile label, action variant, or meld source fails closed.

Two board projections feed the renderer, one per input contract:

```text
SeatObservation (lisjong-engine)  -> build_gui_board_view()
    Human Play / Local Spectator

PolicyInput (lisjong / Arena)     -> build_policy_input_board_view()
    Replay / RiichiLab live
```

`policy_input_board` holds the second one. Replay Viewer and the RiichiLab live source consume the same player-safe `PolicyInput` shape, so the tile / meld / river / seat-order / `InternalAction` label conversions live there once instead of being duplicated per source. It projects exactly one `PolicyInput` into exactly one board and takes the heading string from its caller; it does not interpret decision semantics.

`build_gui_board_view()` takes an optional `orientation_seat`, which chooses only which seat sits at the table's `bottom` position. Human Play leaves it unset and keeps the viewer-relative orientation. It does not change which concealed hand the view carries. `build_policy_input_board_view()` always places the `PolicyInput`'s own `self_seat` at `bottom`, which is the deciding seat for Replay and the bound bot seat for RiichiLab live. `orient_board()` turns an already built board so that a chosen seat sits at `bottom`; Replay uses it for its seat selection. It moves the seating only: `hand_position` keeps pointing at the seat that owns the shown hand.

Do not add a generic `ViewerState` abstraction merely because four sources exist. Extract only concrete common presentation semantics demonstrated by real consumers.

## Replay Viewer boundary

Replay Viewer is a read-only consumer of the `lisjong-arena` durable local game record schema v2. `lisjong-play` does not own or fork the raw record format.

The only record entry point is Arena's supported strict loader:

```text
durable record bundle
        v
lisjong_arena.durable_local_game_record.load_local_game_record()
        v
ReplayTimeline        pure / Tk-free presentation source
        v
ReplayController      navigation source of truth
        v
GuiBoardRenderer
        v
Tk presentation
```

Unsupported schema versions and corrupt / truncated / tampered bundles fail closed as replay-load errors. A rejected record is never presented as a partial success, and opening a record is read-only.

### Replay navigation semantics

One replay presentation step is **one recorded seat decision**. Board state and round identity come from that decision's recorded `PolicyInput`.

Round boundaries use recorded round identity, while round results use the record's typed per-round result facts. They are not inferred from one-environment-step assumptions, event spacing, or point-delta patterns.

`ReplayController` owns cursor, playback state, and speed. Tk widget state is not the source of truth. Playback pacing changes presentation delay only; it never changes the visited decision sequence.

### Static HTML Replay export

`lisjong_play.replay_html` writes the same `ReplayTimeline` as one self-contained HTML file for browser viewing. It is a second presentation of the Replay source, not a new record format or frontend framework:

```text
ReplayTimeline -> ReplayController (per-frame position / round targets / speed intervals)
               -> JSON payload + used vendored tile PNGs (data URIs) -> single HTML file
```

- The payload carries only values already in `ReplayTimeline`; the record path and other local environment details are not embedded.
- Round navigation targets, position text, and speed intervals are precomputed with `ReplayController`, so the page script only moves a cursor and draws. It never computes legality, scoring, or progression.
- The page references no external resource (a `default-src 'none'` CSP is set). Record strings are escaped inside the JSON payload and inserted into the DOM as text only.
- Strict-load failures and unknown tile labels fail closed without writing a file. An existing output file is replaced only with `--overwrite`.

### RiichiLab game review export

`lisjong_play.review_source` projects one Arena seat-review record (lisjong-arena #663), and `lisjong_play.review_html` writes it as one HTML file:

```text
review record JSON -> lisjong_arena.riichilab_review.record (strict reader)
                   -> ReviewTimeline -> html_board + replay_html file writer -> single HTML file
```

- Arena owns the schema, reconstruction, shanten / ukeire, and the reference Policy's choice. Play only subtracts two recorded values and counts decisions.
- The board is built from the subject's `PolicyInput` alone. Opponents' hands stay in a separate field and are drawn only after a user action, per decision.
- `exact`, `same_tile`, `different`, and "not evaluated" stay distinct. `different` is not a judgement of quality.
- Unknown formats or values, and rounds that do not match their decisions, write no file.
- The reader is imported when a record is opened. `requirements-review.txt` pins a separate environment for it, because the `pyproject.toml` pins also select the live viewer's Policies. CI runs the reader contract tests in that environment, without RiichiEnv or the native lisjong module.

### Replay information boundary

The viewer presents recorded facts only.

Allowed examples:

- current decision seat's recorded player-safe `own_hand`
- public scores / rivers / melds / riichi / dora / round metadata
- typed recorded round-result facts
- final result and provenance

Not reconstructed:

- other seats' concealed hands
- missing winning hand / winning tile
- missing exhaustive-draw tenpai seats
- missing riichi-declaration river marker
- missing scoring detail for rounds where the backend did not expose it in time

Multiple seats' `PolicyInput` values must not be merged into a synthetic omniscient state.

Replay presentation never recomputes legality, call priority, yaku / fu, scoring, settlement, round progression, shanten, ukeire, or hidden information.

RiichiEnv 0.4.8 can replace backend result state before a non-final round's enclosing `env.step()` returns. Arena schema v2 therefore stores the strongest authoritative per-round facts that can be captured without replay-side reconstruction. Missing backend facts remain explicitly unavailable; Arena #207 is historical completion evidence for that contract, not an open prerequisite.

## Dependency direction

```text
lisjong-play
    |---> lisjong-engine
    |---> lisjong
    `---> lisjong-arena
```

`lisjong-engine` must not depend on `lisjong` or `lisjong-play`.

The direct `lisjong-arena` dependency currently has two concrete reasons:

1. first-party Policy bridge reuse for live AI seats
2. durable local game record strict loader for Replay Viewer

This is not a commitment to a generic Arena-owned runtime. Reconsider extraction only if another concrete non-Arena consumer needs the same boundary, dependency footprint becomes a demonstrated maintenance problem, or an independent release lifecycle is required.

## Tile presentation

Tile artwork is provided by the vendored FluffyStuff/riichi-mahjong-tiles assets; exact provenance is recorded in `src/lisjong_play/assets/tiles/THIRD_PARTY_NOTICE.md`.

The PNGs hold only the drawing. `tile_art` scales it, places it on a tile body with visible thickness, and turns it toward its seat; `SpriteStore` caches the result per label, width, direction, and state. Both use the standard library and Tk only.

The table is laid out in units of one river tile, measured from the center. Each seat is placed once in its own coordinates (right along the seat, outward from the center) and rotated by quarter turns, so all four seats follow one set of rules. The unit is the largest that fits the window. River tiles break after six per row; a longer last row overlaps its tiles before it reaches the neighboring seat. Other seats' concealed tiles are drawn face down, and their count comes only from the public melds.

Tsumogiri is a gray tile in the GUI and a `*` marker in the CLI. The called tile's position in a meld shows its source seat. These are presentation rules and do not change engine or replay semantics.

## Spectator boundary

Spectator GUI is a live AI-only presentation source. All four seats are real `lisjong.Policy` seats built through the existing `lisjong-arena` bridge, each with its own fresh Policy instance; there is no human selector and no human action-selection UI.

```text
AI Policy x4 (PolicySeatSelector, one fresh instance per seat)
        v
first-party lisjong-engine execution (run_hanchan)
        v
SpectatorSeatSelector      presentation boundary + pacing gate
        v
SpectatorSessionBridge     Tk-free event queue
        v
GuiBoardRenderer
        v
Tk presentation
```

Arena durable-record persistence is not a prerequisite; Spectator writes no record.

### Spectator presentation boundary

One spectator presentation boundary is **one selector decision presentation boundary**: one decision request that the engine driver hands to one seat's selector.

It is deliberately not described as "one action" and not equated with one engine revision. In a reaction window the driver asks three seats for a choice against a single shared revision, so that window produces three boundaries, not one. Round and match completion facts are presented as they are delivered and are not step units.

`SpectatorControl` owns pause / step / speed for that boundary:

```text
present board  ->  gate (pause / step / pacing)  ->  Policy decides
```

- pause stops progress to the next boundary; it never mutates engine state
- step is valid only while paused and releases exactly one boundary
- speed scales the between-boundary delay only, and is never passed into Policy input
- close releases a worker that is paused or waiting, so the window can always be closed

The gate is a single `threading.Condition` touched by the worker (wait) and the Tk main thread (pause / resume / step / speed / close), so there is no lock ordering that can deadlock. Recorded replay navigation stays in `ReplayController`; live execution and recorded playback are not forced into one controller.

Because a board redraw can cost more than a boundary interval at the faster speeds, each Tk polling pass renders only the newest `SpectatorDecisionPresented` it drained. That bounds display lag without changing execution: the board is cumulative state rather than a delta, ordered progress / round / match text is never dropped, and a paused pass carries at most one new board so Step semantics are unaffected.

### Spectator information boundary

Spectator reads only the public engine contracts Human Play already uses: the per-decision player-safe `SeatObservation`, and the delivered `RoundProgressFact` / `RoundCompletionFact` / `MatchCompletionFact`. It does not read `MatchState`, `RoundState`, physical tile identity, or wall / dead-wall state, and it does not recompute legality, call priority, scoring, settlement, progression, shanten, or ukeire.

Concealed-hand scope is **public board only**: the board plus the currently deciding seat's own player-safe hand. The currently pinned `lisjong-engine` exposes no engine-owned four-seat spectator projection, and this repository does not substitute one. Opponents' concealed hands are not inferred, and multiple seats' observations are never merged into a synthetic omniscient state. Widening this scope requires an explicit engine-owned spectator-safe projection, not a consumer-side reconstruction.

Information flow stays one-way: nothing presented to the spectator is fed back into Policy-visible input, and no AI reasoning, HandBelief ground truth, or evaluation artifact is produced here.

### Spectator result presentation

Round results and the final scores / ranking reuse `render_round_completion()` and `render_match_completion()`. Spectator does not imitate Human confirmation semantics: results are appended to the progress panel and the spectator uses pause or the boundary pacing to dwell on them. Human Play's next-round confirmation is unchanged. A worker exception is surfaced as an explicit failure and never presented as a completed match.

## RiichiLab live boundary

The read-only boundary covers presentation. Launching either viewer can start ranked play. Apply the [pre-launch checks](../README.md#riichilab-live-viewer) to the installed pins, profile and resolved player. Arena owns execution and records. AI owners retain decision semantics. Future Learning integration is undecided and must preserve these boundaries.

RiichiLab live viewer is a read-only presentation source over a **live RiichiLab ranked hanchan** executed by `lisjong-arena`. It presents only what lisjong itself can see while playing.

```text
RiichiLab WebSocket ranked      (lisjong-arena owns transport / protocol)
        v
RiichiLabSeatAdapter -> DecisionContext.input (PolicyInput)
        |-> Policy decision / action send      (authoritative execution path)
        `-> BoundedRankedPresentationBuffer    (Arena live presentation seam)
                v
        RiichiLabLiveController                Tk-free display cursor
                v
        policy_input_board -> GuiBoardRenderer
                v
        Tk presentation
```

### Arena live presentation seam

The producer boundary is the supported Arena seam added for this viewer (`lisjong-arena` PR #274, Arena main `60cf4df`): `BoundedRankedPresentationBuffer`, `RankedDecisionPresentation`, `RankedCompletionPresentation`, `RankedFailurePresentation`, and the optional `presentation=` argument on `run_ranked_game()` / `acquire_ranked_game_record()`.

`lisjong-play` is a consumer of that seam only. It does not parse raw RiichiLab `request_action` JSON or base64 `Observation`, and it does not reimplement Arena's profile / credential resolution, WebSocket transport, ranked protocol, retry / reconnect, or durable record writer. Profile and credential resolution, the profile's `policy_factory`, ranked execution, and durable acquisition are called through Arena's public contract. The bot token is read inside the worker, passed straight to Arena, and never placed on a presentation value, a status snapshot, a log line, an exception message, or a record.

### RiichiLab live display control

**Pause semantics differ from Local Spectator, and the difference is the point.**

```text
Local Spectator Pause
    local engine execution gate; the next selector decision does not run

RiichiLab live Pause
    display cursor only; ranked execution and Policy decisions always progress
```

RiichiLab ranked has a server-side response time budget, so GUI pause, stepping, rendering cost, and window operations must never flow back into Policy timing or the WebSocket response path. `SpectatorControl` is therefore **not** reused: it is a worker gate, and reusing it here would change its meaning.

- **Follow Live** renders the newest decision frame. A drain carrying several frames renders only the latest, because the board is cumulative snapshot state rather than a delta.
- **Pause** freezes the display cursor alone. The Arena buffer is still drained on every poll, so terminal facts and Arena-side coalescing counts keep arriving while paused.
- **Step** is valid only while paused and advances exactly one already-received frame. It sends nothing to the ranked worker.
- **Follow Live / Resume** jumps to the newest retained frame and returns to following.

The controller never signals the worker; `detach()` is the only call that touches the Arena buffer's state.

### RiichiLab live bounded history

The GUI-side pending history has its own explicit finite capacity (`DEFAULT_PENDING_FRAME_CAPACITY`), so a long pause cannot grow it without bound. When it is full the oldest undisplayed snapshot is evicted, and the count of frames that were received but never displayed is shown in the status line. Arena's own `RankedPresentationBatch.coalesced_decisions` is added into that same count, so overflow on either side stays visible. Retaining every decision forever is not a requirement of this viewer.

Terminal facts are never dropped by that bound: completion and failure are held outside the frame capacity and surfaced even if the display stayed paused.

### RiichiLab live information boundary

The viewer shows only the bound bot seat's player-visible state, projected from the same `PolicyInput` that Arena handed to the Policy. It does not infer opponents' concealed hands, merge several `PolicyInput` values into a synthetic omniscient state, reconstruct wall or dead-wall contents, or recompute legality, scoring, progression, shanten, or ukeire. Nothing presented here is fed back into Policy-visible input.

Round-result detail that the RiichiLab protocol and the Arena seam do not provide exactly — yaku, han, fu, the winning hand — is not invented. Final rank is not provided by the seam either, so the viewer shows final scores without deriving a placement. Arena guarantees exactly one terminal fact per run, and a failure fact carries only an exception type name, which the viewer presents as a failure rather than a completed match.

### RiichiLab live lifecycle

Arena ranked execution and Policy execution run on a worker thread; Tk widgets are touched only on the main thread, which is also the only thread that drains the Arena buffer.

**Closing the window does not abort the ranked game.** Close detaches the presentation buffer and destroys the window; it sends no cancel or disconnect to the worker. The worker is deliberately **not** a daemon thread, and `launch_riichilab_gui()` joins it after `mainloop()` returns, so process lifetime extends to ranked completion instead of tearing down the WebSocket mid-hanchan. Publishing to a detached buffer is a no-op, so the run finishes under Arena's authoritative lifecycle.

Durable record acquisition stays Arena-owned: with `--record-dir` the viewer calls `acquire_ranked_game_record()` and shows the returned record identity. Live presentation and the durable record are independent consumers of the same run, and the viewer never reads or writes record bytes.

The initial scope is exactly one ranked hanchan. Multiple games, requeue, reconnect, attaching to an already-running Arena process, and IPC are out of scope.

### RiichiLab live browser presentation

`lisjong_play.riichilab_html` is a second presentation of the same RiichiLab live source, next to the Tk viewer. It is not a new source and it does not change the Arena seam or `RiichiLabLiveController` semantics:

```text
Arena ranked worker (non-daemon)
    -> BoundedRankedPresentationBuffer
    -> RiichiLabLiveController.ingest()      server thread only
    -> GET /state JSON -> browser polling -> html_board createBoardRenderer()
```

- **Server boundary.** A single-threaded stdlib `HTTPServer` bound to `127.0.0.1` only; the bind address is an invariant, not an option. Only the server thread touches the controller, which is the same serialization the Tk main thread provides. `Host` must be the loopback address or `localhost` with the bound port, and `POST /control` requires `application/json` and, when an `Origin` is sent, the same origin. Tile images are served only through the canonical tile-label mapping. Responses carry a `default-src 'none'` CSP that allows only same-origin fetches and images.
- **Start boundary.** The ranked run is started by the command only, after the port is bound. The page has no endpoint that starts, restarts, or signals the ranked run; its controls are exactly `pause`, `step`, and `follow` on the display cursor, and unknown commands are rejected.
- **Lifecycle.** Ctrl+C stops the server, detaches the presentation buffer, and joins the non-daemon worker, so the hanchan finishes under Arena's lifecycle exactly as when the Tk window is closed. A browser tab has no lifecycle effect.
- **Information.** `/state` carries the same player-visible frame, counters, terminal facts, and secret-safe worker status as the Tk viewer. The token is never placed on a payload, the page, or console output.

`lisjong_play.html_board` holds the HTML board markup / CSS / drawing script shared by this page and the static HTML Replay export, in the same way `GuiBoardRenderer` is shared by the Tk surfaces. Only the tile source differs (data URIs in the static file, `/tiles/...` on the local server). Its layout uses the same seat-local coordinates as `table_scene` and takes its dimensions from `TABLE_PROPORTIONS`, so the browser and Tk tables keep the same arrangement.

## Non-goals of the current architecture

- project-wide canonical `GameRecord`
- generic frontend/viewer framework
- viewer-side Mahjong rule engine
- record editor / repair path
- database / record library
- arbitrary omniscient replay reconstruction
- AI reasoning / logits / Q-value visualization
- rule selection, multiplayer, save/resume, or AI takeover as implied current features
- per-seat arbitrary Policy league editor
- durable persistence or Arena evaluation from the live Spectator source
- attaching to an already-running Arena ranked process, IPC, or a server-side RiichiLab spectator API
- an omniscient RiichiLab viewer, or viewer-side action override / human takeover

Concrete future needs should be handled by bounded Issues and promoted into this document only when they become current architecture.
