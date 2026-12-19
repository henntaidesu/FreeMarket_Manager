# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

FreeMarket Manager is a **full-stack inventory and order management system** with deep integration to the Japanese Mercari and Yahoo!フリマ marketplaces. It's built as a Vue 3 frontend (Vite) with a Python FastAPI backend, featuring order synchronization, product listing automation, and local inventory management with support for barcode scanning and OCR.

## Database Safety

Which database is safe to write to is decided by the **database name**, not by the backend type.
Read the active name from `backend/system.db` (`system_settings.mysql_database`) or `MYSQL_DATABASE`.

- **`freemarket_test` — test database.** Normal development work, schema migrations, and test data are all fine here. This is the database usually configured in this repo.
- **SQLite (`backend/mercariDB.db`) — local development.** Free to modify.
- **Any other MySQL database — treat as production.** Do NOT run or generate any statement that changes data or schema (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, migrations, seed data, manual ORM writes). Read-only inspection (`SELECT`, `SHOW`, `DESCRIBE`) is fine. If a task appears to require a change there, **stop and ask first**.

When unsure which database is active, check the name before writing — an unrecognized name counts as production.

`db_manage/db_settings.py::is_test_database()` whitelists `freemarket_test` (plus anything in
`TEST_DATABASE_NAMES`) and treats SQLite as a test DB. The production DB name is `mercari`.

**That predicate does NOT gate the startup schema sync.** The two destructive schema-sync steps —
`initialize_database()`'s drop-unknown-tables pass and `BaseModel`'s drop-undeclared-columns pass,
via `db_manage/schema_guard.py::destructive_schema_allowed()` — run on **every** database,
production included, so both stay in sync with the models. `DB_DESTRUCTIVE_SCHEMA_SYNC=0` turns
them off (skipped, not aborted). Every skip *and* every executed drop is written to `system_logs`
under category `schema`. Consequence: pointing the app at the wrong MySQL database, or booting an
older build against production, drops whatever that build doesn't declare.
`is_test_database()` is still used by `assert_data_mutation_allowed()` and `tools/merge_split_families.py`.
Ordinary `INSERT`/`UPDATE`/`DELETE` are **not** gated by anything — the rule above is a convention
you have to follow, not something the code will stop you from breaking.

## Code Organization Rules

- **Target file length: 500 lines.** Keep `.py` files under `backend/` at or below **500 lines**. When a module grows past this, prefer splitting it by feature — convert it into a package (a folder named after the module with an `__init__.py` that re-exports the public API so existing imports keep working) and group related functions into separate files. Keep shared helpers in a `_common`/`_helpers` module and group cohesive features into their own files (and subfolders when a feature spans several files).

- **Exceeding 500 lines is allowed when splitting would hurt.** Some files are more readable whole — a single cohesive state machine, a long linear automation script, or a registry of related definitions. Don't split a file *just* to satisfy the number, and don't refactor an existing over-length file unless you're already changing it for another reason. Current over-length files (all deliberate): `db_manage/db_manager.py` (832), `use_mercari/get_to_du_list/transaction_detail/wait_shipping/ship_finalize.py` (592), `use_mercari/inventory_counters.py` (573), `use_mercari/inventory_batches.py` (542), `use_web/todos/units/todos_query.py` (532), `web_drive/listing/units/post_to_macket/post.py` (526), `web_drive/core/mitm_session.py` (506), `use_mercari/get_order/get_in_progress_order/get_order_info.py` (546). For **new** files, still aim under 500 — go over only deliberately.

  Re-check the list with:
  `find backend/src -name "*.py" -exec wc -l {} + | sort -rn | awk '$1>500'`

## Technology Stack

| Layer | Technology | Details |
|-------|-----------|---------|
| Frontend | Vue 3, Vite, Vue Router, Pinia, Element Plus | Dev: port 9600 (HTTPS), Prod: static SPA |
| Backend | Python 3.11+, FastAPI, Uvicorn | Port 9601 (dev) / 9600 (frozen); `/docs` off by default |
| Database | SQLite WAL mode (default) / MySQL 8.0+ | backend/mercariDB.db (auto-created); MySQL via `DB_BACKEND=mysql` |
| Authentication | JWT (Bearer tokens) | **No expiry by default** (`JWT_EXPIRE_HOURS=0`); revoked via `token_version` |
| Image Storage | Local filesystem (default) / Image Hosting | `backend/imges/`; switchable to a remote image host at runtime — see 图床存储 below |
| Browser Automation | Playwright | Edge/Chromium; drives both Mercari and Yahoo |
| Request Inspection | mitmproxy | SSL/TLS interception (Windows) |
| ML/Vision | EasyOCR, OpenCV, DINOv2 (ONNX Runtime) | Barcode/text recognition + image search |
| AI | DeepSeek (OpenAI-compatible) | Generates Japanese listing title/description |
| i18n | vue-i18n | zh-CN / ja / en — all three locales must stay in sync |
| Packaging | PyInstaller + pystray | Windows .exe with tray icon & log window |

## Development Setup

### Quick Start

```powershell
start.bat   # Windows
```

```bash
./start.sh  # Mac / Linux
```

All-in-one: activates conda env (or auto-creates backend/.venv on Mac/Linux), starts backend & frontend.

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Development (with auto-reload)
python -m uvicorn main:app --reload --host 0.0.0.0 --port 9601
```

First startup auto-creates default admin: `admin / admin` — change immediately in System tab.

### Frontend

```powershell
cd webside
npm install
npm run dev
```

Frontend server: **http://localhost:9600** by default. How the browser gets HTTPS is the
**网页访问方式** switch (System 配置 → 网页访问方式, `src/web_tls.py`, stored in `system.db`,
env fallback `MERCARI_ACCESS_MODE`; takes effect on restart):
- `nginx` (default): uvicorn / Vite listen on plain HTTP, an external nginx terminates HTTPS.
- `direct`: uvicorn **and** Vite serve HTTPS themselves with a system-generated self-signed cert in
  `backend/data/web_tls/` (SAN = localhost + hostname + LAN IPv4 + the domains typed in the UI;
  ≤825 days + serverAuth EKU, or iOS refuses it outright). Camera features (拍照发货 / 扫码) need a
  secure context, so without nginx this mode is mandatory. `server.run()` writes the *effective*
  state to `backend/data/web_tls/state.json`; `vite.config.js` reads it (HTTPS + `https://` proxy
  target) and watches it, restarting itself when the backend comes back in the other mode.
  Only `python main.py` goes through `server.run()` — a bare `uvicorn main:app` is always HTTP
  (`note_external_launch` corrects `state.json` then). `restart.bat` probes health over https
  (`curl.exe -k`) before http.
- **No host binding**: `allowedHosts: true` (DNS-rebinding protection deliberately off, self-hosted
  only) and the HMR client infers its hostname from the page, so any domain or LAN IP works unchanged.
- Behind nginx over https: set `MERCARI_DEV_PUBLIC_ORIGIN=https://yourhost` in
  `webside/.env.development` — only its scheme+port are used, to make HMR connect over `wss` on that
  port. Otherwise the https page's `ws://` socket is blocked as mixed content.

### Production Build (Frontend)

```powershell
cd webside
npm run build  # Output to webside/dist/
```

The FastAPI backend can serve the SPA by mounting `webside/dist`. Override with `MERCARI_WEBSIDE_DIST` env var or disable with `MERCARI_NO_STATIC=1`.

### Packaged .exe: the onefile extraction dir must not live in %TEMP%

`FreeMarket Manager.exe` is a PyInstaller onefile: every launch unpacks DLLs, the bundled `webside`,
the Playwright driver, `mitm_addon.py`, certifi's `cacert.pem` etc. into `_MEIxxxx` and runs from there.
By default that is `%TEMP%`, and Storage Sense / Disk Cleanup deletes `%TEMP%` files older than ~7 days —
an exe left running for a week gets gutted: pages 500 (`index.html` gone), all HTTPS fails (no CA
bundle), MITM restarts can't find the addon, late imports fail, yet the process stays alive.

Three layers, reasons in the `src/meipass_lock.py` docstring: `mercari.spec` sets `runtime_tmpdir` to
`runtime\` **next to the exe**; the very top of `main.py` (before the mitmdump self-invocation guard)
calls `lock_bundle()` (a read handle on every file until exit, so nothing else can delete them) and then
`sweep_stale()` (removes `_MEI*` left by a kill / power loss). **Keep that order**: the sweep tells live
from dead by "rename fails = someone holds files", so our own files must be held first. Logging isn't
configured that early, so `lifecycle._on_startup` prints the result via `log_summary()` after `basicConfig`.
The self-invoked mitmdump child reuses the parent's `_MEI` (PyInstaller recognises it), it doesn't unpack again.

`runtime_tmpdir` is `%_PYI_ARCHIVE_FILE%\..\runtime`, not `runtime`: a relative path resolves against the
**current working directory**, not the exe's (measured), so `restart.bat` / autostart / a shortcut with a
different "Start in" would unpack elsewhere. `_PYI_ARCHIVE_FILE` is the bootloader's **internal** variable
holding the exe path (works on PyInstaller 6.22, undocumented): after upgrading PyInstaller, check the run
window for the "解压目录没落在 exe 旁边" warning — that means it's gone (the sweep then stops by itself).
The exe's folder must be writable (not Program Files). Keep the dir name in sync with `_RUNTIME_DIR_NAME`.

## Project Structure

There is **no `src/routes/` package** — the HTTP layer is `use_web/`, one folder per frontend page.

```
backend/
├── main.py                          # Thin entry: mitmdump self-dispatch, console/log window,
│                                    #   FastAPI app, CORS, /imges route, router + lifecycle
├── mercariDB.db                     # SQLite business data (WAL); system.db = bootstrap config
├── imges/                           # Product image storage (local backend; also thumb/CDN caches)
├── models/                          # Downloaded ML weights (DINOv2 / OCR ONNX) — not DB models
├── tools/                           # sqlite_to_mysql.py, clone_mysql_to_test.py (run via -m)
└── src/
    ├── API.py                       # /mercariV2 root router + /mercariV2/health
    ├── lifecycle.py                 # startup/shutdown orchestration (see Startup Sequence)
    ├── server.py                    # uvicorn launch, TLS resolution, tray, hard-kill on exit
    ├── readiness.py                 # is_ready()/mark_ready() — health 503s until startup done
    ├── auth.py  app_paths.py  system_service.py  memory_recycle.py
    ├── delivery_tracking/            # 黑猫 / 邮局公开查询页的配送履历抓取（纯 requests）
    ├── tray.py  log_window.py  console_win.py     # frozen(.exe)-only Windows UI
    ├── db_manage/                   # Custom ORM: base_model, database, db_manager,
    │   ├── dialects/                #   dialect abstraction (sqlite / mysql translation)
    │   ├── db_settings.py           #   bootstrap store in system.db + is_test_database()
    │   ├── migrate.py               #   SQLite <-> MySQL data migration
    │   └── models/                  #   grouped by domain: inventory/ orders/ system/ todos/ ...
    ├── use_web/                     # ==> THE REST API LAYER (one package per frontend page)
    │   ├── API.py                   #   aggregates all page routers under /use_web
    │   ├── <page>/API.py            #   router; <page>/units/*.py holds the handlers
    │   ├── inventory/image_search/  #   DINOv2-ONNX image similarity search
    │   └── web_drive/               #   browser-automation endpoints (incl. listing dispatch)
    ├── use_mercari/                 # Mercari business orchestration
    │   ├── API.py  auto_relist.py  inventory_counters.py   # 计数模型的权威实现
    │   ├── inventory_stock_apply.py  # ⚠ 已废弃、零调用（旧数量模型，接回去会双重扣减）
    │   ├── mgmt_id_cipher.py     # secret code in item descriptions — the real binding
    │   ├── mgmt_image_cipher.py  # QIM image watermark — embedded but never decoded (see below)
    │   └── sync/  on_sale/  get_order/  get_purchases/  get_to_du_list/  get_notifications/
    ├── use_yahoo/                   # Yahoo!フリマ equivalents (page scraping, see below)
    │   ├── app_api/                 #   手机 App 的 sparkle JSON API（ゆうパケットポスト 发货唯一口子）
    │   └── on_sale/  orders/  todos/  notifications/  seller.py  item_page.py
    ├── web_drive/                   # Playwright automation
    │   ├── core/                    #   manager/, mitm_session, listing_session, yahoo_session,
    │   │                            #   interactive_browser, account_serial_queue, paths
    │   ├── sell_edit_state.py       #   煤炉编辑页按钮回读 + 暂停/恢复的生效校验（共享）
    │   └── listing/ revise/ suspend/ resume/ delete/ yahoo_item/ yahoo_trade/
    ├── task_queue/                  # Background job queue (see Task Queue below)
    ├── ssl_mitm_proxy/              # mitmproxy runner, addon, Windows cert trust
    ├── mercari_proxy/               # Node reverse proxy subprocess (runner.py + server.js)
    └── ai/deepseek_client.py        # DeepSeek: AI-generated listing title/description

webside/
├── vite.config.js                   # Port 9600 HTTPS; proxies /mercariV2, /api, /imges -> 9601
└── src/
    ├── api/                         # One module per resource; index.js re-exports them all
    │   └── http.js                  #   Axios instance + JWT interceptors
    ├── i18n/locales/                # zh-CN / ja / en — all three must be updated together
    ├── router/index.js              # Routes + auth guards
    ├── views/                       # Page components; views/system/* for the system sub-pages
    └── components/ composables/ stores/ utils/ constants/
```

### API Path Convention

Everything is mounted under **`/mercariV2`** — there is no `/api/*` business route
(`/api/health` survives only as a legacy alias registered in `web_static.py`).

```
/mercariV2/health                              # 503 until startup completes
/mercariV2/src/use_web/<page>/<endpoint>       # frontend page APIs
/mercariV2/src/use_mercari/<module>/<endpoint> # Mercari orchestration (auth required)
```

Auth is applied **at the aggregation point**, not per-endpoint: `use_web/API.py` attaches
`dependencies=[Depends(require_auth)]` when including each page router, and `src/API.py` does the
same for the whole `use_mercari` tree. Public endpoints must be exported as a separate
`public_router` and included without that dependency (see `login`, `inventory.public_router`,
`mercari_image.public_router`).

### Startup Sequence (`src/lifecycle.py`)

Order matters and is documented in-file: MITM proxy → mercari-proxy → `init_database()` → image
search indexer → headed-debug flag → Mercari auto-fetch loop → memory recycler → optional
interactive browser → `mark_ready()`. Health checks return 503 until that last step.

## Database Models & Core Tables

Key tables in `backend/src/db_manage/models/`:

- **users**: User accounts with bcrypt passwords
- **inventory**: Products with barcode, SKU, price, quantity, images (filesystem paths in `images_json`; images saved under `backend/imges/`)
- **inventory_batches**: 批次（批次号 / 批次时间 `arrived_at` / 仓位 / 数量 / 备注），一个管理番号下多批。
  批次号按商品自动编号 1、2、3…（不手填、删掉的号不复用）；**批次建好后只有备注可手改**（批次时间、仓位、数量都不行），
  只能新增/删除批次、合并同一所有人的批次（`merge_batches`，并入最早那批，总数不变；货架不同时须选归入所选批次中的哪个货架，
换了货架的件数记 `transfer` 流水，`inbound_receipts` 跟着改指），
  或随售出/出库自动扣减；批次行上的「出库」按钮（`stock_out_batch`）从**该批次**扣减（不走先进先出），总数同步减、记 `transactions` 并写一行 `inventory_manual_outbounds`（编辑弹窗「关联商品」页的「手动出库」列表读它）；仓位只随整件换仓位 / 快递入库改投变动。**已分批商品 `inventory.quantity == Σ批次数量`**，总数在表单上只读。其余直接改
  `quantity` 的路径（售出/出库/回吐/组合级联/拆分）不用管批次：`recompute_listable_quantity`
  先调 `use_mercari/inventory_batches.reconcile_batches`，把差额按到货时间**先进先出**落到批次上，
  所以新增改 `quantity` 的路径事后必须调 `recompute_listable_quantity`。没有批次行的历史商品不迁移，
  首次打开批次页 / 扫码入库时才把当时数量原样转成一个批次。`inventory.warehouse_id` 对已分批商品
  = 先进先出队首批次的仓位；仓位统计与按仓位筛选走 `stock_locations_sql()`。
  **订单 / 待办显示的货架不读它**（队首会随扣减后移）：走 `use_mercari/line_shelves.py`——已扣库存的明细读
  `order_outbound_lines.warehouse_id` 快照（出库 / 预扣 / 改绑时写，重建时由 `line_owners` 带回），未扣的按订单购入时间
  排队依次占用在岸批次（越早的订单分到越早的批次）。组合商品不分批。
  **一个管理番号下可以有多个所有人的货**：`inventory_batches.owner_user_id`（NULL = 随商品）。出库 / 手动预扣
  **扣减前**取先进先出队首批次的所有人（`inventory_batches.head_owner`）写进 `order_outbound_lines.owner_user_id`
  快照；凡是「这一行出库明细算谁的」（订单按归属筛选 / 金额拆分 / 出售结算 / 包材分摊）都用
  `order_outbound_line.OWNER_SQL` = `COALESCE(l.owner_user_id, p.owner_user_id)`，不能直接读 `p.owner_user_id`。
  明细同步重建时快照按库存 id 带回（`description_mgmt_ids/line_owners.py`）。`merge._merge_one` 在两件所有人
  不同时把双方批次与历史明细的所有人落成显式值，所以跨所有人合并不改历史结算。拆分家族并回见
  `tools/merge_split_families.py`。
- **inventory 的条码三列**（`src/inventory_barcode/`）：`product_barcode` = 从商品图识别出的产品条码，
  **不唯一**（同条码按归属人各留一个商品）；`barcode` 仍是内部唯一编号（多为 uuid，没识别到条码就保持）。
  `barcode_scan_status`：NULL 未处理 / found / none（图里无条码，跳过）/ conflict（多个不同条码，候选存 `barcode_candidates`，在系统配置「条码识别 → 处理冲突」人工定夺，
  见 `inventory_barcode/conflicts.py`；定夺只写条码）/
  merged。**识别从不合并**：同条码 + 同归属人的商品进系统配置「条码识别 → 待合并」（`inventory_barcode/review.py`，
  组不落表、每次现算），人工归类后 `merge.merge_into_newest` 并入**组里管理番号最新的那件**（不新开番号；名称、图片人工确认后写到它上面），
  其余商品的批次/在售/出库明细搬过去、旧行软删（`is_delete=1`）并 `merged_into_id` 指向它。
  **疑似借用背面图**（`inventory_barcode/image_dupes.py`）：同条码下两件商品有一张图字节相同、主图却不同、且那张图里识别得出该条码
  → 两边都标出（分不出谁借谁），人逐件选「条码不属于此商品」（清条码、图片保留，状态 `borrowed`，以后识别跳过）或「条码正确」
  （`inventory.barcode_confirmed=1`）。整套图片相同只提示。哈希按图片路径缓存在 `inventory_image_hashes`，计数只用缓存，
  由识别任务 `refresh_all` 与待合并当页补齐。
  归类规则见下方「条码 × 款式 × 品相」。`merged_into_id`：同条码合并后旧商品的去向——**在售描述暗号里仍是旧番号，凡是把解出的
  管理番号映射回库存的地方都必须走 `_resolve_inventory_id`（= `inventory_barcode.resolve_inventory_id`），
  不能只查存在性**，否则会绑到已软删的旧行。历史处理由系统配置「条码识别」开关排一条
  `system.barcode_history` 任务（只识别，幂等）；出品预扣减未结清的组在待合并里不能确认。新增商品上传图片时
  `upload-image?detect_barcode=1` 识别条码。**一码多品**：写入条码前（自动识别 / 框选 / OCR 候选都走
  前端 `assignBarcode`）查 `/inventory/barcode-family`，条码已用在别的商品上就三选一——新款式（`variant_no`
  记下一个号）/ 同款不同品相（沿用所选商品的款式号，另选品相）/ 同一商品（跳转原商品）。
- **条码 × 款式 × 品相**（`inventory_barcode/variant.py`）：三样**分列存储**，不拼进同一字段——`product_barcode`
  纯条码、`variant_no` 款式号、`grade` 品相（S 良品 / A 一般 / J 损坏，NULL 未定）。条码要么**一对一**（款式号全空，
  编号只追加品相 `条码-S`），要么**一对多**（每件都有款式号 `条码-1-S`）；模式不另存，按「该条码有没有带款式号的
  商品」推断，`sync_barcode_mode` 在一对一转一对多时把原有商品补成款式 1。**每个「款式 × 品相」是一件独立商品**
  （各自的图片组与库存），整数 `inventory.id` 不变——图片暗码 / 描述暗号只认它。显示编号由 API 现拼：
  `mgmt_code` = `base_mgmt_id[-款式][-品相]`（`base_mgmt_id` = 同条码第一件的 id，**落库**），`barcode_code` =
  `条码[-款式][-品相]`；库存搜索两种都认。选品相自动带出出品状态（S→new_unused / A→good / J→bad，出品侧
  `CONDITION_ITEM_JA` 因此加了 `bad`）。识别只写纯条码；待合并（`review.py`）按 条码 + 归属人 成组，人工选
  一对一 / 一对多并给每件定款式·品相（`classify`，必须覆盖整组），款式 × 品相相同的合并为新商品
  （并入最新那件：确认名称 + 勾选组合图片）。启动迁移 `migrate_variant_codes` 把旧的 `条码-N` 拆成 条码 + `variant_no`，幂等。
- **inbound_shipments / inbound_shipment_lines / inbound_receipts**: 快递入库（`src/inbound_shipments/`，
  页面 `/#/system/inbound-shipments`）。**系统不管国内库存**，只从快递单开始：草稿不动库存；「发出」时每行生成一个
  **在途批次**（`inventory_batches.stage='transit'` + `shipment_id`），总数 += 装箱数——所以在途的货**可上架、
  可上架公式不变**，但不在任何货架上。到岸后扫码入库 = 在途批次 −N、「今天 × 该货架」的在岸批次 +N，**总数不变**
  （所以快递入库**不能**走 `stock_in`，那会 +N 重复计数）。在途批次：先进先出扣减时排在所有在岸批次之后
  （`_FIFO_ORDER`）、回吐只加到在岸批次、不参与队首仓位 / `stock_locations_sql` / `move_all_batches` / 当日归并，
  批次页不能改删。扫商品码 → 有建议货架就立即入库并大字显示货架号；货架满了**再扫一个货架码 = 把上一条入库记录改投过去**
  （`relocate`，只搬那几件，旧货架原有的货不动）。建议货架**按商品记** = 该商品最近一条 `inbound_receipts` 的货架，
  没有再取 `inventory.warehouse_id`。全部入库完自动关单；手动「清点关单」把在途剩余记为丢失并从总数扣掉。
  货到前在途批次若已被售出扣减，入库会拒绝（「在途库存不足」），只能清点关单。
- **inventory_old / inventory_batches_old**: 重新盘库（2026-10-20）前的整表归档，id 原样保留；新 `inventory`
  从 1500 起编号，所以新旧 id 不会撞。库存计数 / 在售绑定 / 出库扣减都不碰它们。
  **历史订单的出库明细直接指向归档表**：`order_outbound_lines.inventory_archived=1` 表示 `inventory_id` 是
  `inventory_old` 的 id（`OrderOutboundLineModel.save()` 按 id 自动判定，启动时 `backfill_archived_lines()` 幂等补标），
  并且归档行的所有人已快照进 `l.owner_user_id`——所以只看归属的查询（标红 / 按归属筛选 / 分账 / 结算）仍只
  `LEFT JOIN [inventory] p`，条件用 `LINE_BOUND_SQL` 代替原来的 INNER JOIN；要商品详情（名称 / 图片 / 单价）的用
  `LINE_INVENTORY_JOINS` + `inv_col()`（按标记二选一的两次主键查找）。**不要 UNION 两张表当派生表**，那会整表物化。
  改绑 / 归属转化把明细改指新库存时要同时置 `inventory_archived = 0`。扣减库存仍只写 `[inventory]`。两张表注册为模型
  （`models/inventory/inventory_old.py`）只是为了不被启动时的 drop-unknown-tables 删掉。
  **「其他功能 → 历史库存」（`/#/system/inventory-history`）就是库存页本身**（`views/Inventory`，
  `props: { archive: true }`）：请求带 `X-Inventory-Archive: 1` 头，`db_manage/archive_view.py` 的中间件
  在本请求内把 SQL 里的 `[inventory]` / `[inventory_batches]` 改指 `*_old`，并拒绝一切写语句与非 GET 方法。
  所以库存页的读接口不用分叉；但**在 GET 里顺手写库的路径**（如批次页首次打开的 `materialize_legacy`）
  要判 `archive_view.is_active()` 跳过，否则历史页会 500。权限上 `system/inventory-history` 只在带该头的
  请求里算数（`page_access.require_page`）；库存页新调用了别组接口时，也要把这一页加进那组的页面列表。
- **warehouses**: Storage locations (shelf names duplicable per warehouse)
- **inventory_series / inventory_series_items**: 商品系列——用户自定义的一组商品（如管理番号 2101~2104）。
  成员在 `inventory_series_items`（`(series_id, inventory_id)` 唯一），**一件商品可同时属于多个系列**；
  旧的 `inventory.series_id` 由启动迁移 `_migrate_inventory_series_to_items` 搬过来并置空。库存页可按系列筛选，
  关键词搜系列名命中系列下全部商品（`EXISTS` 子句，只依赖 `p`，所以 count 查询也能用）；列表行带 `series: [{id, name}]`。
  删除系列只删成员行。系列管理页可多选系列合并（`POST /merge`，保留第一个，成员取并集）。接口在 `use_web/inventory/units/inventory_series.py`，
  单独的 `series_router` 挂在 `/inventory/series`（须先于 inventory_router 挂载，否则被 `/{pid}` 吃掉），
  页面权限 = 库存 / 系列管理（`/#/system/series`）/ 历史库存。系列管理页按管理番号整组设定成员（`PUT /{sid}/items`）。
- **product_type_category_mappings**: 商品类型主表 (one row = one 商品类型). `inventory.product_type_id` → `mapping_id` (TEXT PK, numeric, auto-incremented on create, never user-visible). See 商品类型映射 below.
- **shop_accounts**: Marketplace account config (headers in `value` JSON field, `platform`,
  `seller_id`). **Renamed twice** — `meilu_accounts` → `mercari_accounts` → `shop_accounts`, with
  startup migrations in `models/shop_accounts/shop_account.py` and a self-check in `db_manager.py`.
  `ShopAccountModel.LEGACY_TABLE_NAME` still holds `mercari_accounts`; older docs/comments use the
  old names, but the live table is `shop_accounts`.
- **yahoo_app_tokens**: Yahoo phone-app OAuth tokens, one row per account (unique `account_id`).
  Deliberately *not* in `shop_accounts.value` — see `use_yahoo/app_api/` below.
- **on_sale_items**: Listing records synced from Mercari/Yahoo
- **purchase_items**: 购入商品（Mercari 「購入した商品」）。一行 = 一件购入商品，唯一键
  `(order_id, item_id)`，不是 `order_id` —— まとめ買い 一笔订单带多件。见 購入した商品 below。
  `settlement_status` / `owner_user_id` 是**代购结算**，与出售结算是两套账，见 代购结算 below。
- **orders**: Orders synced from Mercari/Yahoo
- **image_embeddings**: DINOv2 vectors for inventory image search (see Auxiliary Subsystems)
- **image_assets**: `/imges/<file>` → where that image actually lives. Only images that were moved
  to the image host get a row; no row = still a local file. See 图床存储 below.
- **proxy_users**: 代购用户 —— `purchase_items.owner_user_id` 指向它，**不是** `users`。
  见 代购结算 below。
- **calendar_events**: 日历事项（其他功能 → 日历，`/#/system/calendar`）——**全员共享一份**，
  `created_by` 只用于显示，不参与任何过滤。时间是不带时区的本地时间串，前后端都不转 UTC；
  全天事项不是单独的时间模型，而是被规范成当天 `00:00:00` ~ 末日 `23:59:59`，好让区间查询
  只有「重叠」这一条口径。`is_done` 是侧边栏红点的来源（今天及以前开始且未完成）。
- **task_queue**: Background job rows (see Task Queue)
- **config**: Generic key/value app settings — DeepSeek credentials live here, not in env vars
- **system_logs**, **memos**, **talk_scripts**, **settlement_records**, **desired_price_offers**,
  **bundle_purchase_requests**, **categories**, **game_types**
- **transaction_messages**: 交易留言，`order_no` = 商品ID。**卖家侧待办与买家侧购入共用一张表**，
  整单替换写入；`is_buyer` 恒指「这条是买家写的」，不随视角翻转。见 購入した商品 below。
- **desired_price_offers**: 降价请求，一行 = 一件商品（多个买家的请求整份在 `raw_json`）。状态**逐条**记：
  `decided_offers_json` = 本地处理过的那几条（key = 买家ID@请求时刻），`pending_count` / `state` 每次同步与处理后
  现算（`desired_price/desired_price_state.py`），所以同一商品之后的新请求会回到待处理。煤炉的同意 / 拒绝按条点
  （容器里比对昵称 + 价格，多条时 DOM 未实测）。待办页的「降价请求」chip 不落 `todo_items`（会被煤炉待办同步的缺席软删删掉），
  而是读时从 `notifications` 按商品归并（`use_web/todos/units/todos_price_offers.py`）：24 小时内无新请求、或
  处理到 `pending_count=0` 即算完成。雅虎的价格相談不缓存逐条状态，App API 回读无 PENDING 时补 `pending_count=0`。
- **order_outbound_lines**: Line items for outbound shipments
- **delivery_destinations / delivery_offices / geo_boundaries**: 系统概览「购入热点地图」。
  `delivery_tracking/destinations.py` 对 `orders.status='done'` 且有运单号的订单逐件查邮局 / 黑猫公开履历，**执行走任务队列**
  （`system.delivery_geo`，每条一小批，在任务队列自己的 `delivery` 通道里跑、不挡浏览器任务，分小批只为进度与取消粒度；后台循环只负责有待查就排一条，积压时每分钟续排；
  不在 `TASK_FEATURES` 里，所以不能经接口手动提交 / 重试）：
  **完整履历整份存进 `delivery_destinations.trace_json`**（日本郵便 只保留约 100 天，库里这份是唯一留存；之后查询失败 /
  号码过期都不覆盖它，过期号码记满失败次数不再重试），取送达那条的局作为派送局。局进字典表 `delivery_offices`
  （`office_registry.py`，代码 `jp:<局详情页 id>` 取自查询页「お問い合わせ窓口局」的「配達」行 / `yt:<营业所 JC>`；
  局详情页住所只请求一次），`municipalities.py` 按县内候选名最长前缀匹配出市区町村（政令市到区，代码 = N03_007；
  名称表 `_municipality_data.py`）。`delivery_destinations` 里的县 / 市区町村是写入时的快照，聚合不用 JOIN。
  `accepted_at`（履历第一条 = 承运公司收件时刻）与 `item_kind`（日本郵便 履历上的种别）在查询时写入，旧行由循环里的
  `backfill_trace_fields` 从 `trace_json` 本地补（解析不出时刻记 0）。配送时效一律 = `delivered_at − accepted_at`，
  不用 `orders.shipped_at`（那是点发货通知的时刻，且约四成历史订单没有）。
  **地区分析页**（`/#/region-analysis`，`use_web/region_analysis/`，`views/RegionAnalysis/`）围绕这张图：一个
  `/summary` 接口返回地区指标（订单数 / 成交额 / 客单价 / 到手金额 / 平均送达，地图可切换着色）、配送时效（按方式的
  平均 / 中位 / P90、天数分布、最慢 / 最快地区）、商品偏好（焦点地区的商品与商品类型，lift = 地区占比 ÷ 全国占比）、
  月度趋势与较上一等长周期的增减。筛选复用订单页 `_build_list_filter`（平台 / 卖出账号 / 归属人，`status='done'` +
  `purchase_time`）；按归属人时金额换成 `owner_amt_by_order` 的分账额、商品只算该归属人的明细行。地图点县 / 市区町村
  = 焦点（`DeliveryMap.vue` 的 `focus` 事件），焦点只收窄指标卡与下面几块，地图本身始终全量。逐单拉回来在 Python 里聚合。
  地图组件与系统概览共用，`/dashboard` 接口组的页面权限因此也列了 `region-analysis`。
  局有住所后用国土地理院的住所检索（`geocode.py`，去掉 〒 再逐级截掉番地重试，县名对得上才收）补 `lat`/`lng`，
  同一条任务在查完履历后顺带补历史局；网络失败不记 `geocoded_at`、下轮再试，查不到记 `geocode_error` 不再试。
  地图上的局是**位置气泡**（大小 = 订单数）——邮局 / 营业所的派送管辖范围没有公开数据，不画辖区。
  地图边界存在 `geo_boundaries`（`jp` + `muni-all` + `muni-<NN>`；`muni-all` 是全国市区町村合并图，全国视图放大到
  `DETAIL_ZOOM` 以上时 `DeliveryMap.vue` 自动换成它，两张全国图共用固定 `boundingCoords` 保证切换不跳；约 2MB，接口按
  `Accept-Encoding` gzip），种子在 `delivery_tracking/geo_seed/`（根目录 `mercari.spec`
  打包 `src/**/*.json`），启动时 `geo_store.seed_all()` 按内容 sha1 导入 / 更新，前端经 `/dashboard/geo-boundary/{key}` 读取。
  种子与名称表由 `backend/tools/build_delivery_geo.py` 生成（国土数値情報 N03 经 smartnews-smri/japan-topography 精简后再简化；
  沖縄本岛平移到日本海做插图），代码一一对应。
- **transactions**: In/out stock movements with warehouse tracking
- **cost_records**: 包材目录（页面 `/#/system/cost-records` 只维护 图 / 名称 / 单价 / 关联发货尺寸 `ship_sizes`）。
  **数量按无限计算**：`quantity` 列保留但不再扣减、不再校验，`_deduct_packaging_stock` / `_restore_packaging_stock`
  只留签名。待办发货向导是「尺寸 → 包材 → 发送方法/拍照」：包材页只列 `ship_sizes` 含所选尺寸名的包材
  （没有任何包材关联该尺寸则列全部），恰好关联一种时自动选定并跳过包材页。尺寸名清单在
  `webside/src/constants/shipSizes.js`，须与 `views/Todos/script.js` 的尺寸卡片 name 一致。
- **cost_expenses**: Packaging material usage per order
- **title_keywords**: 出品标题关联词（其他功能 → 标题关联词，`/#/system/title-keywords`）。一行 = 输入词 → 关联词
  （`吧唧 → バッジ`），同一输入词可多行，全局共享。库存表单的出品标题用 `components/ListingTitleInput.vue`
  （`el-autocomplete` 包装）：取光标前最后一个空白之后的那段，找它**被输入词包含的最长结尾片段**（模糊——打「爱」
  列出所有含「爱」的输入词），选中只替换那段，口径在 `utils/titleKeywords.js::matchTitleKeywords`。匹配全在前端，
  词表整表缓存 60 秒，配置页增删改后 `invalidateTitleKeywords()`。替换用取候选时的文本 / 光标快照——
  `el-autocomplete` 选中时会先把整框改成候选词。读接口挂 `system/title-keywords` + `inventory` + `system/inventory-history`。

## 图床存储 (Image Hosting)

Product images live in `backend/imges/` by default. They can be moved wholesale to a separate
[Image Hosting](../Image_hosting) service, configured under System Config → 图床存储.

**`/imges/<file>` is a logical identifier, never rewritten.** Those strings sit in seven business
columns (`inventory.images_json`, `memos.images_json`, `transaction_messages.images_json`,
`image_embeddings.image_path`, `todo_items.qr_image_path`, `todo_items.ship_qr_photo_path`, plus
`shop_accounts.avatar`), and ~20 backend call sites and 5 frontend pages branch on
`startswith('/imges/')`. Rewriting them to absolute host URLs would mean touching every one of those
and would leave no way back. Instead, `image_assets` maps each logical path to where its bytes
actually are, and the switch changes only how that path is *resolved*.

```
src/image_hosting/
├── settings.py    # connection config + active backend, cached in-process (this is the hot-reload point)
├── client.py      # HTTP client for the host's /api/v1
├── assets.py      # image_assets read/write + hot-path cache
└── migration.py   # background local ⇄ host transfer (resumable, cancellable, reversible)
src/image_route.py # GET /imges/{path} — 302 to the host, or read from disk
src/use_web/image_storage.py  # the facade; THE ONLY module that knows which backend is active
```

- **Switching is instant and needs no restart.** The backend setting only decides where *new*
  images are written and how paths resolve; both are read per call through the cached settings.
- **Migration is a repeatable reconciliation, not a one-shot.** Its work set is "local file exists
  and has no mapping row", so a re-run picks up whatever is left. `external_key` (the logical path)
  makes the host side idempotent, so re-running never creates duplicates.
- **Not-yet-migrated images keep working**: no mapping row means "read from local disk". There is no
  window where an image 404s.
- **Upload failure degrades to local**: `_persist()` always writes to disk first, then tries to push
  to the host. If the host is down, the image stays local and the next migration run picks it up —
  a flaky image host must never fail a "save product".
- **Anything needing real pixels** (image-search indexing, AI listing, watermarking, Playwright
  `set_input_files`) must go through `image_storage.read_image_bytes()`, and existence checks
  through `image_storage.image_exists()`. `os.path.exists` on an `/imges/` path is a bug once the
  image host is active.
- **The same rule on the frontend is `/imges/<file>?inline=1`.** With `delivery: redirect` an
  `/imges/` path 302s to the image host, so the bytes arrive **cross-origin**: an `<img>` still
  renders, but drawing it on a canvas taints it and `getImageData` throws (WebKit words that
  `SecurityError` as *The operation is insecure.*). The host sends no CORS headers and shouldn't,
  so `crossOrigin='anonymous'` only breaks the load instead. `inline=1` makes `serve_image` proxy
  that one request regardless of the delivery setting — used by the 蓝牙标签打印 layout step
  (`btPrinter/image.js`; printing itself goes through Dothan's official `lpapi-ble` SDK). **`Inventory` 的 OCR 框选 still sets `crossOrigin='anonymous'` and is
  broken for migrated images** until it switches to the same flag.
- **Short-lived working files stay local** (`local_only=True` + `migration._SKIP_PREFIXES`): the
  `ship_qr_*` photo is opened by absolute path and deleted when the task ends.

**Deployment consequences.** With `delivery: redirect` (the default), the browser fetches images
straight from the image host, so nginx's `auth_basic` / Cloudflare Access no longer covers them —
the host's public URLs are unauthenticated by design (random UUID filenames). Protect the image
host's domain too, or set `delivery: proxy` to route bytes back through this service. Also, an
HTTPS page cannot load `http://` images (mixed content); the settings page warns about this.

## Key Architectural Patterns

### Custom ORM Database Layer

1. **BaseModel** (`base_model.py`): Abstract base defining `get_table_name()` and `get_fields()`
2. **DatabaseManager** (singleton): Manages SQLite connection pooling with WAL mode
3. **DBManager** (`db_manager.py`): Coordinates all model registration, table creation, migrations
4. Migrations handled in `db_manager.py` (e.g., warehouses composite unique constraint)

**Invariant you can silently break: a table targeted by `ON CONFLICT` must have exactly ONE
unique index.** All call sites write SQLite-style SQL; `dialects/_translate.py` rewrites
`ON CONFLICT(cols) DO UPDATE SET …` into MySQL's `ON DUPLICATE KEY UPDATE …` and **discards the
conflict-target column list**, because MySQL has no way to express it. SQLite fires only on the
named columns; MySQL fires on *any* unique key. So the moment a second unique index appears on
such a table, an insert that collides on the *other* key stops raising and silently UPDATEs that
row instead — on MySQL only, with no error anywhere.

Currently safe: the five UPSERT targets (`todo_items`, `notifications`, `desired_price_offers`,
`bundle_purchase_requests`, `image_embeddings`) each have exactly one unique index. `inventory`
(3 unique constraints incl. `barcode`) and `task_queue` (`client_token` + `active_dedup_key`)
have several — never convert their writes to UPSERT without restructuring first.
`_translate.py` also maps `excluded.col` → `VALUES(col)`, which MySQL 8.0.20+ deprecates.

**Startup does two destructive schema-sync passes, both gated by `db_manage/schema_guard.py`:**

- `initialize_database()` (`db_manager.py`) DROPs every table in the schema that no registered
  model declares. `get_all_tables()` is schema-wide, so this is "delete everything that isn't
  mine" — pointing the app at another application's database would wipe it.
- `_check_and_update_table_structure()` (`base_model.py`) auto-adds columns declared in
  `get_fields()` and DROPs columns that are not (both dialects implement `drop_column`).

`schema_guard.destructive_schema_allowed()` runs both on **any** database (test and production)
unless `DB_DESTRUCTIVE_SCHEMA_SYNC=0`, in which case they are skipped with a `system_logs` entry
rather than raising. Executed drops are logged too, so data that vanishes is always traceable.

Removing a field from a model deletes its data on the next startup — **on production too** — so any
migration that needs to read a column being removed **must be registered in the pre-model block of
`init_database()`**, above the `ensure_table_exists()` loop, not below it. With the sync turned off,
undeclared columns/tables simply linger — harmless, since nothing reads what `get_fields()` doesn't declare.

**Dialect traps that only bite on MySQL.** All four cost a real bug; none is caught by
`compileall`, which never executes SQL. Exercise changed SQL in its *actual* calling context.

- **`_listable_sql_expr(materialize_source=…)` must match the statement type.** `True` wraps the
  inner `inventory` in a derived table, required by `UPDATE [inventory] SET listable_quantity = …`
  because MySQL forbids re-referencing the UPDATE target inside a subquery FROM (error 1093).
  But in a **SELECT** that wrapper makes MySQL materialize before filtering, so `JSON_TABLE`
  receives rows whose `combined_items` is NULL (the vast majority) and raises 1210
  *Incorrect arguments to JSON_TABLE*. SELECT sites must pass `False`. The same applies to
  `_combined_reserved_sql_expr`; `_combined_reserved_agg_subquery` never wraps, so it is
  SELECT-safe by construction.
- **`||` is string concatenation only because `sql_mode` includes `PIPES_AS_CONCAT`**
  (set in `dialects/mysql.py` on every pooled connection). Without it MySQL reads `||` as logical
  OR and silently returns 0/1 instead of text. Don't drop it from `sql_mode`.
- **可上架 has exactly one 口径**: `max(0, 库存 − 在售 − 待出 − 组合预留 − 出品预扣减)`, defined by
  `inventory_counters._listable_sql_expr` (the stored value). Two read paths recompute it
  independently — `inventory_helpers` (库存列表) and `on_sale_items_query` (在售明细). Leave a term
  out of any one of them and the same item shows two different numbers on two pages.
- **`transactions` is an audit log, not a source of truth for stock.** Rows are written only for
  *subsequent* in/out movements — an inventory row's initial quantity never gets an `in` row, and
  splits write nothing (physically nothing enters or leaves). Deriving stock from
  `Σin − Σout` therefore yields nonsense, including negative totals. Every stock number must come
  from `inventory.quantity`.

**Decrementing stock**: always an atomic conditional UPDATE — `… SET quantity = quantity - ?
WHERE id = ? AND COALESCE(quantity,0) >= ?` plus a `rowcount <= 0` check — never a pre-check
followed by an unconditional decrement. A read-then-write pair leaves a TOCTOU window that
concurrent requests drive negative. See `orders_outbound/lines.py`,
`inventory_stock.py`, `inventory_split.py`.

### 商品类型映射 (`product_type_category_mappings`)

One row = one 商品类型. Each platform gets **one column holding a JSON array of button positions** —
`mercari_category_positions` / `yahoo_category_positions`, e.g. `"[2,7,1]"` — and the automation
clicks the N-th item at each level. Array length *is* the depth, so there are no fixed 1/2/3-level
columns and no per-platform cap on nesting. Adding a third marketplace = one more column + one entry
in `PLATFORM_POSITION_COLUMNS`; `ProductTypeCategoryMappingModel.positions_for(mapping_id, platform)`
is the single lookup used by the listing dispatcher.

- Mercari clicks `//*[@id="main"]/a[{pos}]` per level; Yahoo clicks the *pos*-th `li` in the bottom
  sheet. Yahoo's helper returns the label it actually hit and the level's item count — position
  clicking cannot self-validate, so that read-back is what makes a misconfiguration diagnosable
  (`位置 N 超出范围（当前层共 M 项）`).
- **A level may also be a category name** (`[7, "PCパーツ", "グラフィックボード・グラボ・ビデオカード"]`, mixed freely):
  a digit-only level clicks by position as before, a text level clicks the option whose first line
  matches (NFKC + whitespace-insensitive) and raises with the level's options when absent.
  Mercari resolves name → position in `post_to_macket/_category_level.py` (shared by listing and
  revise); Yahoo passes `name` into `_CATEGORY_NTH_JS`. `clean_level_text` (and the page's paste
  handler) strips list numbering, Markdown links and `(→ jp.mercari.com)` so a pasted breadcrumb
  list becomes one level per line.
- ヤフオク! is the exception: one ID column `yahoo_auction_category_id` (no positions; see Yahoo section).
- Empty array = not configured. Yahoo 400s up front; **Mercari silently skips category selection**
  (pre-existing asymmetry, not fixed).
- Positions have no upper bound; only ≥1 is enforced. A wrong value fails at listing time, loudly.
- `product_type` must be unique — the 库存/出品 pickers are flat single-level selects keyed on the
  name. Enforced by a save-time 400, **not** a DB unique index (legacy rows may already collide).

### Authentication Flow

1. User logs in via `POST /mercariV2/src/use_web/login/...` (username + password)
2. Backend verifies with bcrypt, creates JWT with `user_id` and `username`
3. Frontend stores token in `localStorage`
4. Axios interceptor (`api/http.js`) adds `Authorization: Bearer <token>` to all requests
5. Backend `require_auth()` dependency verifies JWT, raises 401 if expired/invalid
6. Token expiry: `JWT_EXPIRE_HOURS` env var — **default `0` = never expires** (no `exp` claim is
   written). Sessions are instead invalidated by bumping `users.token_version`, which
   `require_auth` compares on every request — changing a password, disabling an account or
   forcing a logout kills every existing token immediately. Set a positive number to also get
   time-based expiry.

### 门户单点登录（`src/portal_sso/`，系统设置 → 系统关联）

门户（`D:\Project\Portal`）当 OIDC 提供方，本系统当客户端，授权码 + PKCE。对接规格见
`D:\Project\Portal\docs\单点登录对接文档.md`。**本系统这边打开且配齐才生效**（`settings.is_active`），
否则 `/use_web/sso/*` 除 `/status` 外一律 404、登录页不画按钮。配置在 `config` 表 `portal_sso_*` 键，
绑定关系在 `sso_identities` 表（`(provider, subject)` 唯一，subject = 门户用户 id）。

- 回调后**不把 JWT 放进地址**：跳 `#/login?sso_ticket=` 一次性票（进程内 60 秒），前端 POST
  `/use_web/sso/exchange` 换回与密码登录相同的 `{token, user}`——JWT 默认永不过期，进地址栏就进了历史和 nginx 日志。
- 认人：sub → 已绑定用户；否则按用户名（不分大小写）匹配并绑定；都没有则按配置自动新建（不可密码登录、
  非管理员、挂「新用户默认角色」）。同名用户已绑着别的 sub 时拒绝，不自动改绑。**用户名不随门户改名**
  （它是密码登录的登录名）。
- 门户的 `groups: ["admin"]` 有意**不**映射成本系统管理员。

### 系统角色 / 页面权限（`src/page_access.py`）

一个角色（表 `roles`）= 一组可访问的页面；`users.role_id` 指向它。页面 key = 前端路由路径去掉
开头的 `/`（`orders`、`system/purchases`）。**页面清单有两份，必须同步**：后端
`page_access.PAGE_KEYS` 与前端 `webside/src/constants/menu.js`（侧边栏与角色编辑共用这一份）。

- **判定**：管理员不受限；**未分配角色的非管理员也不受限**（上线时不把老账号锁在门外）；
  有角色则只能进勾选的页面；角色行不存在按「什么都不能进」处理。**原先只看 `is_admin` 的功能
  （账号管理、系统角色、单点登录、数据库、图床、网页访问、重启 / MITM、清空日志、归属转化、强制出库）
  都已改成角色功能**——唯一保留的管理员限制是「设置 / 修改管理员账号」（`users_handler._assert_admin_for_admin_change`），
  否则拥有账号管理功能的人能把自己升成管理员。注意拥有「系统角色」功能的人可以改自己角色的权限。
- **后端强制**：`require_page(*pages)` 挂在 `use_web/API.py` 与 `system/API.py` 的各路由组上，
  拥有**任一**页面即放行。列的是「哪些页面会调用这组接口」——订单页读库存、待办页写订单出库与包材，
  所以那几组列了多个页面。**给某页面新增对别组接口的调用时，要把该页加进那组的列表**，否则拥有
  该页但没有那组主页面的角色会 403。`reads_open=True`（店铺账号）= GET 全员可读、写才要页面。
  任务队列、web-drive、use_mercari、系统配置的读取不按页面拦；系统配置页的业务开关写操作要
  `system/config`。
- **即时生效**：`require_auth` 每请求 LEFT JOIN 现读角色（不进 JWT）；前端 Layout 每 30 秒
  `GET /system/me` 重拉，当前页被收回权限即跳到第一个有权限的页面（一个都没有 → `/no-access`）。
  禁用 / 重置密码自增 `token_version` 踢下线；改角色不需要。
- **功能（按钮）权限**是页面下面一层：`page_access.PAGE_FEATURES` ↔ 前端 `constants/permissions.js`
  （两份同步），key = `页面:动作`（`inventory:delete`）。`roles.features_json` = `{页面: [已授权动作]}`，
  **页面不在其中 = 该页全部功能**（勾满保存时也省略，所以给页面新增功能对「全开」的角色自动可用）。
  后端强制：单个接口挂 `require_feature(*keys)`（任一即放行，可混写页面 key 表示「别的页面也调它」），
  任务队列按 `TASK_FEATURES[task_type]` 在 `submit` 里判定；handler 内细分用 `assert_feature`
  （例：只有「改仓位」时 `PUT /inventory/{pid}` 只许改 `warehouse_id`）。前端模板用全局 `$can('inventory:delete')`
  （`stores/auth.js::can`）。没有「编辑商品」时库存弹窗整张表单只读，操作按钮包在一层只管 disabled 的
  `el-form.pef-actions-scope` 里，按各自功能显示（待办处理弹窗同理用 `todos-perm-scope`）。
  文案在 SystemConfig i18n 的 `roleFeatures.<页面key，/ 换成 _>.<动作>`。全部菜单页都已细化；
  系统配置页是「一个分区一个功能」（`SECTIONS[].feature`），分区没权限就不显示。
  `TASK_PAYLOAD_FEATURES` 管「同一任务类型带某字段时多要一个功能」（在售修改带 `relink_inventory_id`）；
  任务重试同样按 `TASK_FEATURES` 判定。
- 归属人下拉用 `GET /system/users/options`（任何登录用户），`GET /system/users` 要 `system/config:accounts`。
- 被用户引用的角色拒绝删除；不能取消自己的管理员 / 禁用自己；至少保留一个启用中的管理员。

CORS defaults to `allow_origins=["*"]` with **credentials disabled** — auth rides on the Bearer
header, not cookies, so the dangerous wildcard+credentials combination never occurs. Setting
`CORS_ORIGINS` to a comma-separated list locks origins down *and* enables credentials.

### Mercari Integration Pipeline

1. User adds Mercari account in Web UI → headers & cookies stored in `shop_accounts.value` (JSON)
2. `mercari_auto_fetch_loop()` runs on startup, periodically syncs orders & items
3. `use_mercari/sync/`: Mercari API client wrappers (fetch orders, items, etc.)
4. `use_mercari/on_sale/`: Incremental listing sync with local DB
5. **Binding a listing / order back to inventory has two sources: the image is primary, the text
   is the fallback.** `mgmt_image_cipher.py` embeds `inventory.id` as a QIM watermark in the
   **bottom-left** of every uploaded image — on every listing, independent of the visible
   `watermark` switch. `mgmt_id_cipher.py`'s `-=~<>` (or `◇◆`) cipher on the **last line of the
   description** is the fallback — **for old listings only: new listings (inventory form + auto-relist)
   no longer write it**, so the image is the sole link. The id to embed is passed explicitly
   (`PostToMarketBody.mgmt_inventory_id` ← task `inventory_ids[0]`, see
   `post_to_macket/_mgmt_code.py`); parsing it out of the description is only a legacy fallback.
   A listing holding N>1 units (专用出品 with a quantity) also gets a **quantity code in the
   bottom-right** (`embed_listing_qty_in_file`, same QIM scheme, its own sync pattern — the
   bottom-left wire format is unchanged). Single items store it as the id repeated N times in
   `image_mgmt_ids` (`[1534,1534,1534]`); `loads_ids` still dedups, `loads_first_qty` reads N, and
   on-sale binding / order outbound lines use it. No quantity code = 1 unit. A single item now tries
   up to 3 photos when the first doesn't decode. `use_mercari/image_mgmt_ids.py` decodes: a single item reads
   **only the first photo**; a まとめ listing reads **every photo, one item per photo**, and the
   「■ 商品内容」 titles only fill in the items no photo was recognized for
   (`uncovered_bundle_titles`). For a single item, the image wins only when it *disagrees* with
   the text — when they agree the text is kept, because combined listings carry their other ids
   and quantities only there (the image holds just the first id).
   - **Corners and on/off are configurable** on the hidden page `/#/x9`
     (`use_mercari/mgmt_image_code_settings.py`, config key `mgmt_image_code_settings`): id code and
     qty code each get 有码/无码 + one of four corners (defaults bl / br; both on → must differ).
     Only new listings follow it; decoding tries every corner (configured first, then the default),
     so old images still decode. 修改关联库存 always embeds, ignoring 无码.
   - Decoding needs the **original** photo (`items/get` `photos`): cell size ≈ short side / 70, so
     an order's ~300px thumbnail has 4px cells and never decodes. Results are cached as JSON in
     `on_sale_items.image_mgmt_ids` (written by detail sync, reused while `photos_json` is
     unchanged) and `orders.image_mgmt_ids` (written by 订单「获取商品说明」); `"[]"` = decoded,
     nothing found. `sync_outbound_lines_for_order` reads them — it runs inside a transaction and
     must never download images itself.
   - The decoder uses float geometry: Mercari downsizes to ~1080, so cells end up non-integer
     (43px → 11.5px) and integer-only alignment drifts across 12 columns — the original decoder
     failed on every phone-sized photo. A three-copy agreement threshold (`_MIN_AGREE`) is what
     keeps CRC8's false positives out; don't relax it. **The wire format must not change**, or
     already-listed images stop decoding.
   - Switching a まとめ order from `bundle_title` lines to image lines changes the line keys, so
     outbound state (`is_stocked_out` / `stock_deducted`) is inherited **by inventory id** —
     otherwise an already-shipped item turns back into pending outbound and ships twice.
   - **Yahoo photos come from the public item page, over plain HTTP** (`use_yahoo/item_photos.py`):
     `__NEXT_DATA__` → `props.initialState.itemsState.items.item.images[].url` — originals on
     `auctions.c.yimg.jp`, longest side 1200, aspect kept, no padding. No login, and sold items
     still open, which is what covers orders that sold before their first detail sync
     (`ensure_order_image_ids`, called from 更新列表 / 单行刷新). Read **only that node** and check
     `item.id` — the page is full of other yimg images (recommendations, the `auc-pctr` resize
     proxy). A 公開停止中 item has no public page; detail sync then falls back to the edit page's
     `img` tags, stripping the `auc-pctr.c.yimg.jp/i/` prefix and query (that fallback is
     unverified live). `image_mgmt_ids._download` whitelists `.yimg.jp` on top of Mercari's CDN.
   - **What counts as "one item per photo" is `is_photo_bundle(title, description, platform)`**,
     deliberately wider than `_is_matome_listing_bundle_by_title_and_description`: a Yahoo title
     containing 「まとめ買い」 (or 「まとめ商品」) qualifies even when the description has no
     「■ 商品内容」 list — those can only be bound by photo. Mercari titles count only
     「まとめ商品」: 「まとめ買い歓迎 / 割引」 is ordinary single-item sales copy there. Orders read
     the title from `orders.remark` and the platform from `orders.platform`.
   - **修改关联库存** (在售修改弹窗的按钮) rebinds a listing whose codes still carry a pre-盘库
     `inventory_old` id. `on_sale_items/units/on_sale_items_relink.py` maps old → new (same internal
     `barcode` → same 条码+款式+品相 → same name; read-only), the dialog swaps the cipher and the
     images, and `on_sale.revise` carries `relink_inventory_id`: images get the new id re-embedded
     before upload (`revise/units/revise_relink.py`), and after a confirmed submit a full detail sync
     rebinds inventory + moves the 在售 count. Bundles are refused. Yahoo has no image editing
     otherwise — `yahoo_item/units/photos.py` (upload new, then delete old) is **unverified live**:
     the delete-button DOM was guessed, and it raises with the tile HTML if a delete doesn't take.
6. Browser automation (`web_drive/`): Playwright for listing operations
7. SSL MITM proxy: Captures HTTP traffic to harvest tokens the public API does not expose

### 購入した商品（`use_mercari/get_purchases/`）

其他功能二级页 `/#/system/purchases` 的数据源：**只读记录**，同步 + 列表 + 筛选，不碰库存、
成本、结算。下面写的是煤炉侧；**雅虎购入走 App API**（`use_yahoo/purchases.py`，不开浏览器）：
`user/v1/users/self/items/purchase` 列表 + `v2/items/{id}/buyer` 取引详情（卖家 / 进度 / 运单号 / 整段留言），
写进同一张 `purchase_items`（`platform='yahoo'`，`order_id` = `item_id`）。`sync_purchases_core` /
`refresh_purchase_detail_core` / 自动获取循环按 `shop_accounts.platform` 分派；没做 App 登录的雅虎账号跳过。
`v2/items/{id}/buyer` 的响应**带本人收货地址与电话，不入库**（同煤炉）。雅虎行在详情弹窗里能
「受取評価」（`POST /purchases/{item_id}/receive` → `v3/items/{id}/receive`，评分固定 GOOD）与发留言
（`v2/items/{id}/message`）；煤炉行发留言复用订单面板的 `send_order_transaction_message`，煤炉的受取評価仍在待办页。
雅虎购入的受取評価 / 发留言提交之后的回读**失败只回报不抛**（`refresh_error`），否则前端报失败、用户重发，卖家收到两条；列表同步对已抓过详情的行**不覆盖** `state` / `purchased_at`（以详情的 `order.progress` / `purchaseTime` 为准）。雅虎取消的购入（`STATE_CANCELED`）每次同步时若仍是「未结算」(0) 就改成「无需结算」(2)——购入结算的口径不看交易状态，不改的话取消的单会被算进应收；只动 0，人工标过的不碰。账号弹窗的「购入」自动同步项对雅虎账号也显示。

抓取与出品一覧同构（MITM 截获 → 滚底点「もっと見る」→ 合并），下面几条是实测出来的，
动它之前先看：

- **接口是 `GET api.mercari.jp/v1/orders?pageSize=48&imageType=IMAGE_TYPE_JPEG`**，
  翻页加 `&pageToken=<上一页响应的 nextPageToken>`；`nextPageToken` 为空串即到底。
  URL 里**没有任何账号标识**（买家就是登录者），所以响应文件是单一 latest 文件
  （`purchase_orders_latest_response.json`，与 todolist / notification 同款），
  多账号靠 `run_mercari_serial_async` 串行隔离，不像在售那样能按 seller_id 分文件。
- **「もっと見る」只在返回条数填满前端自己那份 48 时才渲染**，跟 `nextPageToken` 无关：
  把 pageSize 改写成 5 做过对照，响应带着非空 token 但按钮不出现、滚到底也不自动加载。
  所以循环只按 token 决定要不要继续，按钮找不到就停并记 `paging_stalled`。
- **翻页是增量的**：列表按购入时间倒序，一整页订单号在本地全都有 → 更旧的必然也有，
  就此停止（`stopped_early`）。首次同步本地为空，会一路翻到 token 为空，即全量导入。
- **该接口不返回金额**，页面上也不显示——要价格得逐单打开 `/transaction/{item_id}`，
  不在这一页的范围内。所以 `purchase_items` 没有价格列。
- **购入记录不会从列表里消失**（取引完了后仍在），因此**不做缺席软删**，也没有 `is_delete`：
  同步只 upsert。这也是它比在售同步安全的地方——抓取不完整最多少写几行，不会误删。
- **状态是原样保存的枚举名**（实测到 `STATE_WAITING_SHIPPING` / `STATE_WAITING_BUYER_REVIEW`
  / `STATE_COMPLETED`，全集未知）。前端只对已知值显示中文，未知值原样展示，筛选下拉的选项
  由 `/purchases/states` 从库里现有数据算出来，不写死对照表。

**取引详情（`purchase_detail.py`）** —— 列表接口给不了的东西，来自逐笔打开买家视角的
`https://jp.mercari.com/transaction/{item_id}`。没有"购入详情"这一个接口，数据散在四处，
而且**后两个按交易状态才出现，缺席是正常态、不是失败**：

| 接口 | 给什么 | 何时有 |
|------|--------|--------|
| `transaction_evidences/get` | 金额 / 各项运费 / 支付方式 / 卖家ID / 配送方式·负担·时效·発送元 / `status` / 各时间戳 | 总是（卖家侧订单回填用的是同一个接口、同一个响应文件） |
| `items/get` | `seller` 对象（昵称·头像） | 总是 |
| `shipping/get_info` | 配送方式显示名（兜底用，见下） | **ゆうゆう 的页面不调它** |
| `delivery/status`（ヤマト）<br>`delivery_japan_post/status`（日本郵便） | 追踪号 `denpyo_no` + 配送状态 | **仅已发货后** |
| `reviews/get_by_item` | 双向评价（`given_review` / `received_review`） | **仅 `done` 后** |

- **配送这一路按运送公司分叉，两条都要认**：らくらくメルカリ便（ヤマト）走
  `delivery/status`，状态文案在 `yamato_status_name`（「作業店通過」）；ゆうゆうメルカリ便
  （日本郵便）走 **`delivery_japan_post/status`**，状态文案在 `shipping_detailed_status`
  （「引受」）。追踪号两家都叫 `denpyo_no`。只认 ヤマト 那条的话，日本郵便 的订单**永远**
  抓不到追踪号（实测 m95160587087 就是这样）。
- **配送方式名取自 `items/get.shipping_method.name`，不是 `shipping/get_info`**：
  ゆうゆう 的取引画面**根本不调** `shipping/get_info`（它走 `delivery_japan_post/*`），
  只认后者的话日本郵便 的单子这一列永远为空。`items/get` 两种运送方式都带 `{id, name}`，
  而且本来就在抓。`shipping/get_info` 只留作兜底，且**不能当必等项**——把它列进必等会让
  每笔日本郵便 的单子白等满超时（`_wait_for_both_captures` 传 `require="messages"`）。
- **等 `transaction_evidences/get` 要能重新导航**：`_wait_transaction_evidence_mitm` 自己
  只轮询不导航——它是给"每笔新开一个浏览器"的卖家侧订单回填写的，那里页面刚开必然发请求。
  购入详情是**同一个浏览器连开 N 个取引页**，偶发一次没发起请求就会干等满 90 秒然后报
  「未截获」。所以这里按 30s 一轮重新导航重试（总时长仍是 `PURCHASE_DETAIL_TIMEOUT_SEC`）。
- **卖家信息不要去打 `users/get_profile`**：同一页会调它两次（一次登录者自己、一次卖家），
  单文件抓包分不清是谁。`items/get` 里本来就带完整 `seller`，而且已经在抓了。
- **`transaction_evidences/get` 的响应里带买家本人的收货地址**（姓名·电话·住址）。
  按要求**不入库**——`_evidence_fields` 只挑需要的列，地址字段根本不会进 row。
- **`shipping/get_info` 与 `transaction_messages/get_messages` 是单一 latest 文件，且与卖家侧
  待办流程共用**。连抓多笔时上一笔迟到的响应会串号（「某单显示了别单的交流/发货信息」），
  待办那边已经解决过：直接复用 `transaction_detail/_captures.py::_wait_for_both_captures`
  （按响应自带的 item_id 校验），别另写一份。
- **抓取时机是「新增自动 + 未完成重抓 + 单条按钮 + 确认收货后」**：候选集 =
  `detail_synced_at IS NULL` ∪ `state <> 'STATE_COMPLETED'`（`find_detail_candidates`）。
  已完成且抓过的不再碰，所以稳态成本只随**未完成笔数**走，不随总笔数走。详情在**列表同步
  那同一个浏览器会话里**接着抓，省掉每笔重开浏览器。一轮上限 `PURCHASE_DETAIL_MAX_PER_RUN`
  （默认 20，与待办详情预抓同理），剩下的下轮再来。
- **待办页「待收货」的 确认收货 完成后会立刻重抓这一笔**
  （`transaction_detail/buyer_receipt.py::_refresh_purchase_after_receipt`）。那条待办
  （`kind=Shipped` + `title=受取評価をしてください`）与 `purchase_items` 里的一行**是同一笔
  交易的两个视角**：受取評価 一提交，取引就变成 `取引完了`、双向评价也才有值，不立刻抓的话
  `/#/system/purchases` 会一直显示「等待评价」直到下次购入同步。抓取就着**評価那个浏览器
  会话**做（在 `close_session` 之前），省掉另起一个 `purchases.refresh_one`；超时另设
  `_PURCHASE_REFRESH_TIMEOUT_SEC`（60s，短于默认 90s）因为它跑在用户等着的阻塞请求里。
  两个前提别拆：**本地没有这笔购入记录就直接跳过**（`save_detail_row` 找不到行会返回 False，
  那趟导航与 MITM 等待纯属白费），以及**失败只回报不抛出**——評価已提交且不可撤回，
  刷新失败把整个「确认收货」判成失败是最糟的结果；该行仍在候选集里，下次同步会补上。
  因为多了这一步，`confirmBuyerReceipt` 的 axios 超时从 60s 改成了 `timeout: 0`
  （与 `confirmCancellationReceipt` 同惯例，进度走 sync-progress 轮询）。
- **`detail_fetch_failures` 到上限即退出候选集**（同 `PRECACHE_MAX_FAILURES` 的道理）：
  一条永远打不开的取引页（例如交易取消后的「閲覧できません」拦截页）否则会拖住每一轮同步。
  单条按钮 `purchases.refresh_one` **不受这个上限约束**——人点按钮就是在决定要再试一次。
- **详情会回写 `state`**：取引画面的状态词经 `EVIDENCE_STATUS_TO_STATE` 映射成列表那套
  `STATE_*`，命中才写、未收录的不猜。这样一笔刚完成的交易立刻退出重抓候选集，不用等下次
  列表同步。原始状态词另存 `evidence_status`，两列同一时刻由同一个响应写出，不会互相漂移。
- **交易留言复用 `transaction_messages` 表**（`order_no` = 商品ID），整单替换，不另建表：
  自己的在售商品买不到自己手上，两边的 `order_no` 撞不上。`is_buyer` 的含义也**不因视角翻转
  而改变**——始终是「这条是买家写的」，购入这边即本账号自己发的那些（`local_sender_id` 传
  `transaction_evidences.buyer_id`）。**留言不翻译**：卖家侧译成中文是为了读着回信，购入这边
  是只读记录，`text_zh` 留空。没截获到消息接口时保留旧留言，绝不用空列表把历史抹掉。

### 购入商品的展示状态（四态）与配送履历

**煤炉买家侧只有三个状态**，中间那个 `STATE_WAITING_BUYER_REVIEW` 从「卖家点了発送通知」
一直挂到「买家提交受取評価」，把**在途**和**已到手待评价**压成了一个。本地按到货与否把它拆开：
`等待发货 → 等待收货 → 等待评价 → 交易完成`。

- **拆分只发生在读取时**，`db_manage/models/purchases/purchase_delivery.py::display_state_sql`
  是唯一口径，`state` 列仍原样存煤炉的值。列表同步 / 详情回填照旧覆盖 `state`，两边不打架——
  否则每次同步都得小心别把本地推进的状态写回去，那是一条早晚会漏的规矩。
  `find_list` 把它作为 `display_state` 列一并返回，`_build_filter` 的 `state` 参数、
  `/purchases/states` 下拉也**全走这个表达式**：三处但凡有一处用回原始 `state` 列，
  就会出现一个「选了查不到任何行」的等待收货。`STATE_WAITING_RECEIPT` 是本地合成值，煤炉没有。
- **到货判定有两个来源**（`delivered_sql`）：`delivered_at`（承运公司履历，唯一带时间的）与
  `delivery_status_name` 命中送达词。**不要用 `is_delivered`** —— 实测一笔状态文案已是
  「お届け先にお届け済み」的购入，该字段仍是 0（m67663910332），它不是「是否已送达」。
- **「待收货」待办出现即推进状态**（`get_to_du_list/purchase_link.py`）：那条待办
  （`kind='Shipped'`）与 `purchase_items` 的一行是同一笔交易的两个视角。待办同步比购入同步轻
  得多，所以用**纯 SQL** 抢先把状态推到受取評価待ち并记 `shipped_at`，页面不用等下一次购入
  同步。推进是**单调**的（只从「未知 / 等待发货」往前走，已完成的不会被残留待办拖回去）且幂等。
  运单号另说——它只在取引画面的 `delivery(_japan_post)/status` 里，所以对**本次新插入且本地还
  缺运单号**的那几笔另开一次浏览器补抓（`refresh_purchase_details_for_items`，共用
  `PURCHASE_DETAIL_*` 的开关与限流）。这一步失败只是运单号晚一点，状态那条线不受影响。
- **时间轴 = 购入 → 发货 → 到货 → 评价**（详情弹窗）。`shipped_at` 有三个来源且**写一次不再改**
  （取引详情 `status_set_at`@`wait_review`、待办创建时间、承运公司履历第一条），相差不过几秒，
  让先到的说了算，免得同一行的时间来回跳。结算时间不在时间轴上——那是人工对账的标记，
  不是交易节点；发货期限也挪去了 facts，它是期限不是发生过的事。

**配送履历（`src/delivery_tracking/`）**：点运单号 → 后端直连黑猫 / 邮局的**公开查询页**，
解析履历后写回 `purchase_items`（`delivery_trace_json` / `delivered_at` / `delivery_carrier`）。

- **不走浏览器也不入队**：两家都是服务端渲染 HTML，不认账号、没有 JS 依赖，一次 `requests`
  一两秒就回来。用 Playwright 会为一次只读查询开浏览器、还要抢账号串行队列。
- **ヤマト 需要给那一个域名放宽 OpenSSL 安全级别**：`toi.kuronekoyamato.co.jp` 只提供
  `AES128-GCM-SHA256`（静态 RSA，无前向保密），OpenSSL 3.x 默认 `SECLEVEL=2` 直接拒绝，
  症状是 `SSLV3_ALERT_HANDSHAKE_FAILURE`，看着像网络故障（curl 默认更松，所以 curl 能通）。
  `_common._LegacyCipherAdapter` 只挂给这个前缀，证书链与主机名校验不动，**别放宽到全局**。
- **两家的单号都是 12 位数字，分不开**，所以承运公司只从 `delivery_carrier`（详情回填时按
  请求 URL 认）或 `shipping_method_name` 判定，判定不出就 400。猜错只会收到一句「伝票番号誤り」，
  看着像单号坏了，其实是问错了公司。
- **ヤマト 的履历不带年份**（`09月23日`），按「当前年，比现在晚一天以上就退一年」推。
  日本郵便 带完整年份。两家的时刻都是 JST，固定 +09:00 转 epoch（日本无夏令时）。
- **解析用正则**（仓库里没有 bs4/lxml，为两个页面引解析依赖不划算）。页面真变了会变到匹配不到，
  那时返回的是「解析不出履历」而不是错数据；承运公司自己说查不到（`伝票番号誤り` /
  `お問い合わせ番号が見つかりません`）则原话转述，两者不混为一谈。
- 缓存：**已送达的不再查**（履历不会再变），在途的 10 分钟内复用，弹窗「刷新」强制重查。
  查询失败但有旧结果时，旧履历照常返回并附带这次的错误。

### 代购结算（`purchase_items` 的 `settlement_status` / `owner_user_id`）

**替谁买的、跟他结没结**。与「出售结算」`use_web/system/settlement`（侧边栏同名菜单，
页面 `/#/system/settlement`）是**两套账，互不引用**——那边按日期区间给已完成订单分账，
问「卖出去的钱跟归属人怎么分」；这边一行一个标记，问「替人买的东西跟这个人结没结」。
所以不共用 `settlement_records`，也不共用 `orders.settlement_excluded`。SQL 与口径集中在
`db_manage/models/purchases/purchase_settlement.py`。

**分两个页面**：`/#/system/purchases`（购入商品）是逐行改标记与归属人的地方；
`/#/system/purchase-settlement`（购入结算，`views/system/PurchaseSettlement/`）是按人对账
的地方——选购入期间与账号，**只看未结算**：每个还有未结算的归属人一张卡片，折算
人民币（复用出售结算的 `/settlement/exchange-rate`），明细带商品图，再整批「标记已结算」。
已结算的行只从工具栏「已结算单」回看（只读）。购入商品页的汇总条同样恒为未结算口径
（前端给 `stats` 固定传 `settlement_status=0`），与列表的结算筛选脱钩。它**没有**
出售结算那套结算固定费分摊 / 分成比例 / 手续费率 / 结算记录快照：代购的结算状态就落在 `purchase_items`
那一列上、可以来回改，不需要再存一份快照。

- **三态可来回改**：`settlement_status` 0=未结算 / 1=已结算 / 2=无需结算，默认 0。
  与 `orders.settlement_excluded` 的「一次性不可撤回」刻意不同——代购是按人对账，
  标错归属人或标错状态必须能退回。`settled_at` 跟着状态走：标为已结算写时间，
  退回未结算 / 改成无需结算一律清空，免得一行显示「未结算」却挂着上次的结算时间。
- **归属人取的是 `proxy_users`（代购用户），不是能登录系统的 `users`**：那个人多半
  根本不用这套系统，不该为了在下拉里出现就给他开一个能登录的账号。`inventory.owner_user_id`
  仍指向 `users`——库存归属人问「这批货是谁的」（必然是系统里的人），这里问「这笔代购跟谁结」。
  两个列同名、不同表、不同问题，改动时别顺手把另一个也改了。
  代购用户在 系统配置 → 代购用户 维护（`use_web/system/proxy_users/`），**被购入记录引用时
  拒绝删除**——否则会留下一批指向已消失 id 的行，页面只能显示成「用户{id}」，对账时谁也说不出
  那是谁。筛选里 `owner_user_id=0` 是哨兵值，表示「未指定归属人」（`proxy_users.id` 自增从 1 起）。
- **写入只有一个 SQL 口径**：`POST /purchases/settlement` 按 `ids` 改（单条即 `ids=[id]`），
  `POST /purchases/settlement/by-filter` 按筛选条件整批改（购入结算页的「标记已结算」）——
  后者只是**换一种选行方式**，取到 id 后仍走同一个 `mark_settlement`，`settled_at` 的处理
  不会分叉。行 id 由后端按条件取，不让前端翻页凑齐：跨页会漏，翻页期间数据还会变。
  by-filter 的 `from_status` 是**只动当前处于该状态的行**，页面传 0，这样已标成「无需结算」
  的行不会被一键覆盖——那是另一个决定。
  清空归属人必须传 `clear_owner=true`——`owner_user_id=null` 与「这次不改归属人」长得
  一模一样，拿它当清空就没法「只改状态、保留归属人」了。
- **筛选支持购入期间**：`_build_filter` 的 `start_ts` / `end_ts` 按 `purchased_at` 闭区间筛，
  `find_list` / `aggregate_stats` / 两个 HTTP 端点都透传。`purchased_at` 为 NULL 的行带区间时
  自然落选——对账要的是「这段时间买的」，时间不明的不该混进任何一期。
- **`GET /purchases/stats` 里有两套筛选口径，别混**：`total_*` 用**完整**筛选（含
  `settlement_status`），所以汇总条与下方分页列表对得上；`by_settlement` / `by_owner`
  刻意**忽略 `settlement_status`**，否则一点「未结算」其余两个桶就归零，既没法当对照，
  也没法再当筛选切换点用。
- **金额口径是 `成交价 + 支付手续费 + 买家运费`，三项全来自取引详情**。没抓过详情的行
  三项都是 NULL、按 0 计入，**汇总必然偏低**，所以 `no_detail_count` 一并返回、页面明着
  提示还有几笔没算——别把那个偏小的数字直接当结论。`paid_price` 不参与：余额支付时它是 0，
  不是这笔花了多少。
- **同步不会覆盖这些列**：列表同步与详情回填都是「读出整行 → 只改自己那几个字段 → save」，
  所以 upsert 不碰结算标记。

**顺带一个通用陷阱**：给**已存在**的表在 `get_indexes()` 里新声明索引**不会生效**。
`ensure_table_exists()` 只在表不存在时走 `_create_table()`（索引在那里建），表已存在则走
`_check_and_update_table_structure()`，那里只补列、不碰索引。补索引要在 `db_manager.py`
的迁移段里显式建一次——见 `_migrate_purchase_items_settlement_indexes()`，它是少数**两种方言
都要跑**的迁移（MySQL 库同样是老表加新列，不是「从最终 schema 全新建库」）。

### Yahoo!フリマ (PayPayフリマ) Listing

`shop_accounts.platform` (`mercari` default / `yahoo`) selects the marketplace. Implemented for
Yahoo: **listing, on-sale list+detail sync, revise/suspend/resume/delete, sold-order sync +
single-order refresh + order-status batch refresh + fee backfill, auto-relist, todo sync,
notification sync, Cookie 注入, and the todo 处理 flow (trade detail / 发货 / 交易留言)** — 发货 covers
ゆうパケットポスト / mini too, via the App API (see `use_yahoo/app_api/` below). Also via the App API:
the three notices a seller must answer — 価格の相談 (`Yahoo:dosdo`), 商品への質問 (`Yahoo:qosqu`),
まとめ買いの相談 (`Yahoo:goere`, its bulk id is only in the App deep link `args.url`) — handled in
`use_yahoo/app_api/negotiation.py` + `use_web/notifications/units/yahoo_actions.py` + the notifications
page's `YahooRequestDialog.vue`; seller-initiated cancel before shipping (`app_api/trade_cancel.py`,
orders detail dialog; after the POST it never raises — an unconfirmed read-back returns `confirmed: False` + `warning`, the order is still refreshed, and the todo is only closed when `CANCELED` was read back); buyer-side purchases (see 購入した商品). **Unverified live**: まとめ買い accept/deny
bodies (the App code building the deny body failed to decompile) and the seller cancel. Still
Mercari-only: 一键好评, QR/扫码 (Yahoo has no equivalent — its 配送コード is issued server-side,
nothing to scan). The account dialog shows the **PayPay 残高** (`GET paypay/v1/balance`; Yahoo sales land in PayPay — `user/v1/users/self/wallet` is the card list and is deliberately not read). Violation notices (`Yahoo:ccsbe` 公開停止 / `ccsts` 検索未掲載 / `vosdo` 違反報告) have their own 违规 chip. The buyer-side `Yahoo:rsura` todo jumps to the purchases page (`?keyword=<item_id>`). **Yahoo 集荷 is still not implemented**: `otegaruDelivery/pickup` needs `pickupDate`/`pickupTime` values the APK doesn't enumerate (server-provided). A 取引キャンセル notice (`Yahoo:obscl`) newly inserted re-reads that order's trade
page (same as 取引完了), so a buyer cancel returns stock without a manual 更新状态.

**Every account-driven entry point dispatches on `shop_accounts.platform`** — the auto-fetch
loop, the account page's 同步数据, on-sale sync / full-update / fetch-detail (single + batch),
order sync + single-row refresh + batch status refresh, todo sync, todo 处理, and
listing/revise/suspend/delete, and Cookie 注入. Unsupported
combinations skip with a note or return a clear 400; nothing falls through to a Mercari
implementation with a Yahoo account. Note the profile key is **not** a platform hint — a Yahoo
account's main profile is also named `mercari_{id}` — so anything keyed on an `account_key` has to
resolve the platform from `shop_accounts` (see `proxy_inject.py::_platform_of`), never from the key.

Yahoo has no usable list/detail API — every page is server-rendered, so `use_yahoo/` parses pages
with the automation browser. Two things make that tolerable: item cards carry a structured
`data-cl-params` attribute (`rcconid` / `opentime` / `wl` / `viewcnt` / `srchcnt`), and the parsed
rows are fed into the **existing Mercari writers** (`apply_on_sale_list_sync`, `_upsert_order`), so
soft-delete, inventory counters and order upsert semantics stay identical across platforms.

- `use_yahoo/on_sale/list_sync.py` — `/my/item/selling` → `on_sale_items` (`platform='yahoo'`).
  **That page holds both publicly-listed and suspended items**, and a suspended card swaps its
  「N日前に出品/更新」 line for 「公開停止中」 — the only signal, so `status` is `stop` when that
  line is present and `on_sale` otherwise. Writing them all as `on_sale` (as it used to) doesn't
  move any counter — `LISTED_STATUSES` already spans both — but locally nothing shows which items
  are suspended.
  `出品数: N/100` counts **only the public ones** (measured: 28 cards, 10 public, header said 10),
  so the completeness gate that guards absence-based soft-delete compares public-collected against
  that number — comparing it against the whole card count, as it used to, is always true and the
  gate never fires. The list pages **50 per page via `?page=N`** (an earlier "page 2 is empty"
  finding was measured with <50 items). The footer 「1~50件/59件」 gives the cross-page total of
  *all* cards (public + suspended); when present the gate compares against that instead. Reading
  only page 1 kept the gate shut forever past 50 items, so delisted/sold Yahoo items never left 在售.
- `use_yahoo/on_sale/detail_sync.py` — reads the **edit page**'s form fields (textarea gives the
  description verbatim, so the `-=~<>` mgmt cipher survives) and feeds a Mercari-shaped pseudo
  `items/get` response into `detail_sync_inventory_from_item_get_response`. This is what binds a
  Yahoo listing to inventory and consumes the listing reservation; it runs automatically for newly
  inserted items after each list sync (`WEB_DRIVE_ON_SALE_SYNC_AUTO_DETAIL=0` disables it).
  **The edit page does not always render the form**: Yahoo's `getInitialProps` 302s `/edit` back to
  `/item/{id}` when the seller's item is `isInspecting` or has a まとめ買い in progress. Observed on
  items right after listing (2026-11), while the public API showed `isInspecting: false` for them —
  which trigger fired was never confirmed, and it can't be predicted from outside.
  When no description textarea is found, name / description /
  `timeToShip` fall back to the public page's `__NEXT_DATA__` (`fetch_public_item`, same enum).
  Two entry points, and picking the wrong one is a silent bug: `sync_yahoo_item_details` is the
  **batch** form and folds per-item failures into a stats dict, while `sync_yahoo_item_detail_one`
  is the **single-item** form that mirrors Mercari's `fetch_detail_and_sync_inventory` — same
  `{api, sync}` shape, same progress reporting, and it raises instead of swallowing. The 在售详情
  弹窗's 同步数据 button (`/fetch-detail`) needs the single-item form: fed the batch stats, the
  frontend finds no `sync` key and reports 未写入库存 on every Yahoo item, success or not.
- `use_yahoo/orders/sold_sync.py` — `/my/item/sold` + each `/item/{id}/trade/seller` → `orders`
  (`order_no` = Yahoo item id). Status is matched **only in the page's first 400 chars**: the
  trade page keeps a hidden 取引キャンセル dialog in the DOM that makes whole-body matching report
  every pending order as cancelled. Unrecognized status → skipped and reported, never guessed.
  After shipment the page rewrites itself: the status line becomes 「商品の発送を通知しました」
  (→ `wait_review`), 配送方法 switches from the pre-ship 「おてがる配送（…）」 to the concrete method
  (e.g. ゆうパケットポスト（専用箱/シール）), and the tracking number appears under
  「配送のお問い合わせ」 — not 「送り状番号」. All three are parsed; `_upsert_order` writes
  `carrier_display_name`/`tracking_no` only when non-empty so the two platforms never blank
  each other's values.
  **A sold-list card is the `<a>` itself** — the list has no `li`, so `a.parentElement` is the
  container holding *every* card and reading its `innerText` silently gives all rows the *first*
  card's title and price. Scope card parsing to the anchor. Item name is also taken from the trade
  page (the line above the 成交价 / 売上履歴を見る block), so single-row 刷新 can correct it without
  the list. `thumbnails` must be stored as a **JSON array string** (`["https://…"]`) like Mercari's —
  the orders table `JSON.parse`s it and renders a bare URL as no image.
  **「更新列表」is incremental, same 口径 as Mercari's `sync_new_data`**: the sold list (取引中 +
  取引完了) is paged newest-first and the crawl **stops at the first card already present in
  `orders`** — everything below it is older and is neither re-read nor rewritten. Only cards the
  local table doesn't have get a trade-page visit, so a sync costs one page load per *new* sale
  instead of one per open trade. Unknown cards sitting *after* the watermark on that same page are
  still collected (free — no extra page load), but the crawl never pages past it. With an empty
  `orders` table there is no watermark and it pages to the end: that one-time full import is the
  only way in, since Yahoo has no equivalent of Mercari's separate 「获取历史数据」. Existing rows
  are refreshed by 「更新状态」 (`batch_refresh.py`) and by the 取引完了 notice — never here.
- `use_yahoo/item_page.py` — reads a listing's description from the **public** item page. The order
  → inventory binding needs the mgmt cipher in the description, normally taken from
  `on_sale_items.listing_description`; but an item that sold before its first on-sale sync has no
  such row, and a sold item's **edit page 404s**, so it can never be backfilled from there.
  `_resolve_description` in `sold_sync.py` therefore falls back: on_sale_items → the order row's
  stored description → the item page. Two traps on that page: the description is collapsed behind
  「もっと読む」 and **the cipher is the last line**, so it must be expanded before reading; and once
  expanded the container also swallows the 購入日時/公開日時/出品日時 block, so parsing must cut at the
  first metadata line rather than trim trailing blanks (trimming stops at 出品日時 and leaves the
  cipher stranded mid-text, where `parse_trailing_cipher_mgmt_tokens` won't see it).
- `use_yahoo/seller.py` — Yahoo has no seller_id in any payload; it is scraped once from the
  `/user/{id}` link on `/my` and written back to `shop_accounts.seller_id`. That same link also
  carries the nickname (first line of its text), which is what the account dialog's 获取基础信息
  button returns for Yahoo — **no MITM**, unlike Mercari where seller_id only exists in the
  `items/get_items` query string. Like Mercari's button it does not persist; the form saves.
  Avatar is deliberately not synced: Yahoo's profile header has no avatar `<img>`, only
  `_next/static` icons, so there is nothing safe to pick. New-account fetches run against the
  `yahoo_prepare` pre-login session, which `resolve_prepare_alias` now isolates per user the same
  way it always did for `mercari_prepare`.
- `web_drive/yahoo_item/` — revise / suspend / delete all live on one page
  (`/item/{id}/edit`, public domain — the `-sec` host 404s) whose form is identical to the listing
  form, so `post_to_yahoo._fields` is reused. Buttons: 変更する / 出品を停止する / 商品を削除する
  (a stopped item shows 出品を再開する in place of 停止する). Page primitives live in
  `units/_page.py`, the four actions in `units/item_edit.py`.
  **Success is judged by Yahoo's own rules, never Mercari's.** Mercari's 変更する leaves the edit
  page after the click; Yahoo's 停止/再開 mutate in place — the URL stays on `/edit` and only the
  button flips. (Mercari's own 一時停止/再開 behave the same way, which is why they were the two
  actions that shipped without a result check — see `web_drive/sell_edit_state.py`.)
  So `_run_edit_page_action` reloads the edit page and reads the buttons back: 停止 ⇒
  出品を再開する appears, 再開 ⇒ 出品を停止する returns, 削除 ⇒ the edit page 404s. Anything else
  **raises** — returning a `done: False` dict makes the task-queue worker record the task as
  *success*, which is exactly the "task succeeded but the listing never moved" bug. Errors carry a
  dump of the buttons actually on the page, so a Yahoo copy change is diagnosable from the task row.
  Buttons are clicked by accessible role first, then by JS first-line text (Yahoo "buttons" are not
  always `<button>`). The confirm-dialog helper only looks inside an open sheet / `[role=dialog]`
  **that does not contain the other action buttons** — the edit page's sticky action bar is itself
  `bottom: 0`, and mistaking it for the dialog re-clicks the button just pressed.
  Yahoo delete also calls `reconcile_listing_counts` itself: Mercari's delete re-runs the whole
  on-sale list sync to settle 在售 -1, but a row already soft-deleted here never re-enters the next
  sync's absent-set (`apply_on_sale_list_sync` reads via `find_all`, which excludes `is_delete=1`).
- `web_drive/core/yahoo_session.py` — same MITM + cookie-clone session as Mercari, only with
  `cookie_domains=("yahoo","paypay")`; `export_cookies_full` filters by domain, so without this the
  Yahoo session is silently logged out.
- `use_yahoo/todos/todo_sync.py` — the one Yahoo endpoint that is a clean JSON API:
  `GET /api/v1/notices/todo?result=30&offset=0` (login cookies required). Yahoo todo types map to
  their own `Yahoo*` kinds (`ooesh` → `YahooShipRequest`) rather than onto Mercari kinds — reusing
  `WaitShippingCard` etc. would make the todos page run Mercari-only ship/QR automation on a Yahoo
  row. The kind *is* listed in `_WAIT_SHIPPING_COND` so 発送依頼 lands in the 待发货 chip — and it
  must also be in `_WAIT_SHIPPING_KINDS_PY`, the Python twin used by the 期限 sort key; the two
  are documented as one 口径 and silently drifted apart once. The todo payload carries **no
  发货期限**, and `on_sale_items` is not a usable source either (an item that sold before its first
  on-sale sync has no row there at all), so the deadline is read from the **public item page** —
  `<th>発送までの日数</th><td>2〜3日で発送</td>` — by the same
  `fetch_and_store_shipping_durations` Mercari uses, dispatched on `platform=`. Unlike Mercari
  it re-tries every sync for any undeleted 発送依頼 still missing the value: Yahoo returns the
  full todo list each time and soft-deletes the rest, so the retry set is bounded by open trades.
  This naming is also what keeps 一键好评 and Mercari's 详情预抓 off Yahoo rows for
  free — they all filter on Mercari `kind`/`title` constants that no `Yahoo*` value matches.
  **Two sync entry points, and calling the wrong one just silently does less work**:
  `sync_yahoo_todos` is the list-only form; `sync_yahoo_todos_with_details` is the twin of Mercari's
  `sync_todos_with_details` and is what every sync caller uses (待办页同步 / 账号同步数据 /
  自动获取循环) — list sync → precache each todo's trade page into `todo_items.detail_json`
  (`use_yahoo/todos/precache.py`, only the two kinds that *have* a seller trade page; an unknown
  `Yahoo:*` kind like `rsura`/商品の発送 is a **buyer**-side notice whose seller page doesn't exist)
  → on a newly-inserted 発送依頼, link-sync 在售 + 订单 once. The precache shares Mercari's
  `detail_fetch_failures` column, `PRECACHE_MAX_FAILURES` and `TXDETAIL_PRECACHE_MAX_PER_RUN`,
  because both compete for the same serial browser lane of the task queue.
- `web_drive/yahoo_trade/` + `use_yahoo/todos/trade_actions.py` — the todo 処理 flow. The whole
  Yahoo transaction lives on one page, so this package splits by *action* (`_page` sheet/row
  primitives, `detail`, `ship`, `message`) rather than by page.
  - **发货 is one form, not a wizard**: 品名 (maxlength 17) + サイズ + 発送場所, then one button.
    That button is the state machine — it reads 「発送情報を入力してください」 and is disabled until
    all three are set, then flips to 「配送コードを表示する」. `ship.py` **verifies the flip before
    clicking** and aborts otherwise; a half-filled submit issues a 配送コード for the wrong size and
    the postage difference gets billed later. `dry_run=True` stops exactly at that check.
  - **ゆうパケットポスト / ゆうパケットポストmini are unavailable *on the web* — they ship through
    `use_yahoo/app_api` instead** (see 雅虎 App API 发货 below). Don't re-investigate the web side:
    the trade page itself says so — `※ゆうパケットポスト、ゆうパケットポストminiをご利用の場合は、
    アプリ版で発送手続きをしてください` — and the サイズ sheet simply never lists them. It is **not**
    client sniffing: probing the same trade as desktop Edge, as Android Chrome (with CDP
    `Emulation.setUserAgentOverride` so `navigator.userAgentData.mobile === true`, touch, 412px)
    and as iPhone Safari (390px) returns a byte-identical `['ゆうパケット','ゆうパケットプラス',
    'ゆうパック']`. The option list is server-rendered — it is not in the web JS bundle at all — so
    no amount of UA/viewport/Client-Hints spoofing changes it. `detail.py::_APP_ONLY_RE` still lifts
    that notice into `ship_form.app_only_note`, and the 处理 panel shows it **only when no App token
    is configured** — once the App path is available the notice would be actively misleading.
  - **Size/location options are read from the live page, never hard-coded** — the list changes with
    the 配送会社 (日本郵便 → ゆうパケット/プラス/ゆうパック; ヤマト has its own). They're read off the
    sheet's `input[type=radio]` → first text leaf of its `<label>`, which is the same string
    `_SHEET_CLICK_JS` matches, so enumerate and click can't drift apart. Scanning `li/p/label` text
    instead returns the same option at several nesting depths (`ゆうパケットプラス` *and*
    `ゆうパケットプラス24cm×17cm以内`).
  - **The 配送会社 is not fixed at listing time** — the サイズ sheet's title row reads
    「おてがる配送（日本郵便）」 with a 「配送会社の変更」 link on the right, usable until the 配送コード is
    shown (`units/carrier.py`). Switching replaces both the size *and* the location lists, so it must
    happen inside the size sheet **before** picking a size (`_select_row(..., carrier=)`), and the
    location after. The current carrier is read **only from the open sheet's title** — closed sheets
    stay in the DOM on desktop, so body-wide text can hold both names. The other carrier's options are
    **not** part of the regular detail fetch (that would flip the carrier on every precache); the
    wizard's 「配送会社の変更」 reads them on demand (`/yahoo/carrier-options`, cached under
    `ship_form.carrier_options[vendor]`), and `/yahoo/ship` gets `carrier` **only when it differs**
    from the trade's — the unchanged path never touches the link. Size names don't overlap between
    carriers, so the existing "row shows the picked size" check doubles as the carrier check.
    **The change is never saved on its own** — closing the size sheet or leaving the page reverts it, so
    carrier → size → OK → 発送場所 → 配送コードを表示する must run in one page visit (`ship_yahoo_item`);
    even the read-only options fetch has to pick a size and press OK before opening 発送場所
    (`detail._commit_carrier_change`), or that sheet can't be opened / shows the old carrier's list.
    ⚠ The layer opened by 「配送会社の変更」 is **unverified live**: picking tries radio name/value =
    vendor enum, then label text, then the deepest text match; every failure raises with the sheet text.
  - **ヤマト's names come from the APK** (`core_entity/ShipMethod` / `ShipPlace`): sizes ネコポス /
    宅急便コンパクト（EAZY） / 宅急便（EAZY）; 発送場所 ヤマト営業所 / セブン-イレブン /
    ファミリーマート・ファミロッカー・宅配ロッカー（PUDOなど） / スマリボックス / 自宅など（ヤマト運輸の集荷）.
    An option's restrictions and surcharge are **not** in its name leaf but elsewhere in its row
    (「※ネコポス利用不可」, 「税込50円」), so `_page.sheet_option_details` takes the outermost ancestor
    holding only that radio and parses `notes` / `fee` / `disabled` / `unavailable_for`; they ride along as
    `ship_form.{size,location}_option_details`. The wizard greys out a location that can't pair with the
    picked size, and `_select_row(..., paired_with=size)` refuses it before clicking. The final
    "row shows the picked option" check falls back to a **unique** substring match, because those long
    names may be echoed abbreviated — two options matching = refuse. **集荷 is not implemented**: the
    App's `/otegaruDelivery/pickup` wants a pickup address + `pickupDate`/`pickupTime`, the web form
    presumably too, so the submit button stays pending and ship aborts with the page's buttons dumped.
  - `発送場所` is an `h3` row, not a `<button>` like `サイズ` — hence the unified "click the element
    whose first line is X and let React bubble it" helper instead of `get_by_role`.
  - The page has no trade API at all: `__NEXT_DATA__` carries only an empty Redux state and no XHR
    fetches trade data — it is server-rendered HTML. Messages are parsed as `sender / text / stamp`
    from the row containing a relative-time leaf.
  - Endpoints are a separate `/{todo_id}/yahoo/*` group; the Mercari `transaction-detail` endpoints
    now **400 on a Yahoo todo** rather than opening `jp.mercari.com/transaction/z…`.
  - The **frontend** 处理 panel is the *same* dialog for both platforms (`views/Todos/index.vue`);
    only the 发货 section swaps to Yahoo's three-field form, keyed on `isYahoo`. That is what puts
    Yahoo on the same 关联库存 → 包材 → 出库 rails: `onSubmitYahooShip` reuses
    `validatePackagingBeforeShip` / `commitShipPackagingAndOutbound` and refuses to submit until a
    local inventory match *and* a packaging choice exist, exactly like Mercari's 発送 button. A
    separate Yahoo-only dialog (the deleted `YahooTradeDialog.vue`) shipped without ever touching
    包材 or 出库, so a Yahoo sale silently skipped both ledgers.
    "Already shipped" is `ship_form.pending === false` — the App (post-box) path has no QR to
    keep, so `isPackedDetail` can't key on `qr_image_url` the way Mercari does. The **web** path's
    配送コード (ゆうパック / ゆうパケット / プラス) is an inline `data:image/png` on the trade page;
    `trade_actions._persist_code_image` saves it to `todo_items.qr_image_path` after shipping and on
    every detail fetch (skipped when the bytes are unchanged), so the row becomes 已打包 like Mercari's.
    **Yahoo does not remember the 発送場所 picked at issue time**: every reload of an issued trade
    falls back to the first option (ヤマト営業所) and draws *that* location's code — a セブン-イレブン
    shipment reopens showing the 営業所 QR. The pick is kept locally as `detail_json.shipped_location`
    and `fetch_ship_state(shipped_location=)` re-selects it before reading, so the cached location and
    `qr_image_path` stay on the code that was actually printed. One trade has several todo rows
    (発送依頼 + 取引メッセージ…) each with its own `detail_json`, so the value is looked up **across all
    rows of the trade** (`_trade_shipped_location`, deleted rows included) and only trusted when it
    carries `shipped_location_at` (written at ship time). Never write the page's read-back location
    into `shipped_location` — unrestored, it is the first option, and once stored it can't be corrected.
    After clicking 配送コードを表示する the page sits on a 「読み込み中...」 layer while the code is
    issued — `ship.py` polls for the code (`CODE_WAIT_TIMEOUT_MS`) rather than reading after a fixed wait.
- `use_yahoo/app_api/` — **雅虎 App API 发货**（`sparkle-secure.yahooapis.jp`）。The phone app's
  backend is a real JSON API with **no client attestation** — `Authorization: Bearer` plus a few
  copied headers (`X-UUID` / `X-BCOOKIE` / `os` / `os-version` / `app-version` / `User-Agent`, all
  from `qy.IdentifierInterceptor`) is enough from this server. Used **only where the web cannot
  reach**: ゆうパケットポスト / mini shipping, 価格相談 / 質問 / まとめ買い, seller cancel, and the
  buyer side. Everything else stays on page automation. Relative Retrofit paths resolve against
  `https://sparkle.yahooapis.jp/` (`j80/d0.java`), not -secure. Network errors (timeouts, refused connections) are re-raised as `YahooAppApiError` (status 0) so every caller can show a reason; for non-GET calls the message warns the request may already have been processed.
  - **Endpoints** (all verified present in the APK's `zy.SparkleService` — the gateway answers a
    NestJS 404 for anything else, so guessing paths is useless):
    `GET /v2/items/{itemId}/seller` (→ `sellerId`/`buyerId`/`orderId`, `order.vendor`,
    `order.progress`, `order.isShipCodeCreated`, `order.jpYupacketPost.confirmCode`) →
    `GET /v1/items/{itemId}/jpPostMaterialCodeCheck` (→ `OK`/`SAME`/`NG`) →
    `POST /v2/items/{itemId}/shipcode` → `POST /v3/items/{itemId}/shipping`.
    `postage.method` is the `ShipMethod` enum name (`JP_YUPACKET_POST`…) and `postage.vendor` the
    `ShipVendor` name (`JAPAN_POST`); the enum ↔ 日文名 table lives in `app_api/trade.py`.
  - **発行配送コード and 発送通知 are merged into one action, by request.** Yahoo's own app guides
    「発行 → 郵便ポストに投函 → 発送通知」, and splitting them is the safer reading — merging tells the
    buyer "shipped" while the parcel is still in hand and starts their 受取期限. The operator here
    scans the code immediately before posting, so `_ship_yahoo_todo_via_app` issues the code and
    then notifies in the same call. **A failed notice never rolls back** the (irreversible) code
    issue: it returns `ship_notified: false` + `notify_error`, and the panel keeps a
    「补发发货通知」 button wired to `/yahoo/notify-shipped`, which now exists only for that retry.
    打包时间 is recorded at the code issue (same 口径 as the web path); the order status refresh
    happens after the notice, because that is when Yahoo actually moves the trade.
  - **`SAME` from the material-code check is a failure, not a warning** — that 専用箱/シール has
    already been bound to another trade, and reusing it misroutes the parcel.
  - **Login is in-app, and Yahoo has no credential API — stop looking for one.** Every
    `login_type` the SDK supports (`SSOLoginTypeDetail`: app_zerotap / app_onetap / app_deeplink /
    app_browsersync / app_login_refresh_token / …) either needs an SSO token that already exists,
    or is `webview_yconnect` — the app itself just loads `login.yahoo.co.jp/config/login` in a
    WebView and lets the user type. `/yconnect/v2/slogin` takes `token` + `snonce`, never a
    password. So `use_yahoo/app_api/oauth.py` drives the app's own **authorization** endpoint
    (`/yconnect/v2/authorization`, `response_type=code id_token`, `redirect_uri=yj-paypay-fleamarket:/`,
    PKCE S256, `display=inapp`, `sdk=7.5.0a` — all lifted from the APK's `i60.AppAuthorizationRequest`)
    and lets Yahoo render the login page. Verified: that URL 302s to
    `login.yahoo.co.jp/config/login?.src=yconnectv2&ckey=<client_id>&auth_lv=pw`.
    **An Android emulator buys nothing here** — the "Android-ness" of this flow is a UA string and
    a custom URI scheme; there is no attestation anywhere.
  - **The login browser is a separate profile (`mercari_{id}__appauth`), opened `fresh=True`.**
    That isolation *is* the "app token must not share the web session" requirement: its cookie jar
    is invisible to `__sync` / `__todo` / the main profile, and either side can be logged out
    without touching the other. `fresh` matters — a leftover session makes Yahoo skip the login
    page, so the user could never switch accounts.
  - **The code comes back in the URL *fragment*, and only the `response` event keeps it.**
    `response_type=code id_token` is the OIDC hybrid flow, so the response is fragment-encoded:
    `yj-paypay-fleamarket:/#code=…&state=…`. Chromium treats that as an unknown scheme and all
    three of `response` (Location header), `request` and `requestfailed` fire — but **`request` /
    `requestfailed` have the fragment stripped** (measured: they yield a bare
    `yj-paypay-fleamarket:/`) and usually arrive *first*. So `web_drive/yahoo_app_login.py` listens
    to all three but accepts only a URL that actually carries `code` or `error`; taking
    whichever arrives first yields an empty shell and a bogus "state 不匹配" error.
    `_parse_redirect` reads fragment *and* query for the same reason.
  - **Tokens live in `yahoo_app_tokens` (one row per account), not in `shop_accounts.value`**:
    that column is rewritten from a whitelist by `_norm_headers_dict`, which would silently drop
    them on any account edit. The login flow above is the **only** way to obtain them — there is no
    paste-a-captured-token path, because expecting a user to run a packet capture isn't a real
    workflow. Renewed automatically against
    `https://yjapp.auth.login.yahoo.co.jp/yconnect/v2/token` (`grant_type=refresh_token`, public
    client, **no secret** — see APK `m50.RefreshTokenClient`). Verified against the live endpoint:
    the access_token rotates and the expiry extends. **Refresh is lazy** — it fires from
    `_ensure_access_token` right before an App API call (or once on a 401, then retries); there is
    no background timer, so a token only renews when something actually ships.
    Yahoo *may* rotate the refresh_token too (the SDK reads one back, though an observed refresh
    returned the same one), so a refresh writes back whichever tokens the response carries and
    keeps the old refresh_token when none is returned. Refreshes are serialized per account by a
    lock that re-reads the row inside it — if Yahoo does rotate, two concurrent refreshes would
    otherwise make the loser present an already-invalidated token and report a good account as dead.
  - **The 发货 UI is the same multi-step wizard as Mercari's**, sharing one dialog
    (`shippingDialogVisible`) but its own step keys — 包材 → `ysize` (品名 + 尺寸) →
    `ylocation` *or* `yqr`. Sizes are merged: web options (read off the trade page) + the App-only
    two, the latter only when a token is configured *and* the wizard's carrier is 日本郵便 *and* the
    trade is still `WAIT_FOR_SELLER_SHIP` — **not** gated on `order.vendor`: the `/shipcode` body
    carries `vendor=JAPAN_POST` itself, i.e. it changes the carrier at issue time (unverified live on a
    trade listed as ヤマト; a refusal happens before any code is issued). **Which branch the third step takes is the same split as
    the backend's**: post-box → `yqr` → App API; the other three → `ylocation` → page automation.
    Don't reuse Mercari's `size`/`facility` steps — they read a hard-coded Mercari size table.
  - **The material code is photographed, and the shot goes to the task queue — not to a blocking
    request.** The `yqr` step reuses Mercari's capture machinery verbatim (`qrVideoEl` / `qrShot` /
    `openQrCamera` / `takeQrShot`) and, like Mercari's post-box flow, submits straight from the
    shot — no separate verify button and no confirm dialog. Submission goes to
    `POST /{todo_id}/yahoo/ship-qr` (`yahoo_ship_qr_endpoint`), which decodes the image with
    `qr_photo.decode_qr` (zxing-cpp) + `parse_material_code` **before enqueueing** (a photo that
    can't be read 400s on the spot instead of failing minutes later in a task), stores the photo,
    marks the row `ship_qr_state='shipping'`, and enqueues. `ship_via_app` still re-checks the code
    against Yahoo *before* the irreversible `POST /shipcode`.
    It deliberately reuses Mercari's **`todos.shipping_qr` task type** rather than adding a new
    one: the `ship_qr_state` reset on failure/cancel/restart (`worker.py`, `tasks_handler.py`) and
    the close-处理-dialog session guard (`_BROWSER_HOLDING_TASKS`) all key on that type, and a new
    type would have to re-register in every one of them — missing one leaves rows stuck in 发货中.
    `handle_shipping_qr` dispatches on the todo row's `platform` (read from the DB, not the
    payload) into `_run_yahoo_shipping_qr` / `_run_mercari_shipping_qr`.
    **「配送コード issued but 発送通知 failed」 is a task failure**, matching Mercari: the code is
    irreversible and the buyer hasn't been told, so a green "success" would bury it. The row goes
    back to 待发货 (`ship_qr_state='failed'`, photo kept) and the fix is the panel's 补发发货通知
    button, never a re-run (Yahoo rejects a second 発行).
  - **発送通知 success soft-deletes the todo** (`_finalize_shipped_todo`: `is_delete=1` +
    `shipped_finalized=1`), same as Mercari's `finalize_post_shipping`. Yahoo returns the full todo
    list each sync and the shipped `ooesh` disappears from it, so absence-based soft-delete would
    get there eventually — but not until the next sync, leaving a finished trade sitting in 待发货.
    `shipped_finalized=1` is what stops a sync that ran before Yahoo's list caught up from writing
    it back with `is_delete=0` (see `_upsert_todo_row`). The manual 补发 endpoint finalizes too.
  - **The QR payload is not the material code.** It reads
    `PYP:01/JT2603CAAAAAA00645638626DH62WS;` — Yahoo wants only the 30 chars in the middle.
    `parse_material_code` applies the app's own regex verbatim
    (`^PYP:[0-9]{2}/([0-9a-zA-Z]{30});$`, APK `he/o1.java`) and takes group 1; sending the whole
    string gets a flat rejection with no hint why. It is idempotent, so an already-extracted code
    passes through unchanged. Yahoo also answers a malformed code with **HTTP 400, not
    `status: NG`** — `check_material_code` folds a 400 into `NG`.
  - **品名 (`contentsGroupName`) is validated before anything leaves this server**
    (`app_api/contents_name.py`, same rule as the app's `nb/a.java`: non-blank, ≤17, NFKC then
    lossless EUC-JP round-trip). A **まとめ買い** trade page has an *empty* 品名 box (z708827142),
    and the fallback title `＜まとめ買い＞ …` is listing copy, not a 品名 — `suggest_contents_name`
    strips bracket tags and trims by word, and the wizard's size step now has an editable 品名 field.
    Checked at enqueue (`/yahoo/ship-qr`, `/retry-ship-qr`) and in `ship_yahoo_todo`, so a bad name
    400s on the spot instead of failing inside the task at `/shipcode`. App API 4xx messages now
    carry the response body — before, the task row only said `HTTP 400`.
  - **「重新扫码」works for Yahoo too** (`qr_retry.py`): safe because `ship_via_app` re-reads the
    trade and refuses if a code was already issued. The panel hides it once `yahooShipped` (code
    issued, only the notice missing) — that case is still 补发发货通知.
- `use_yahoo/todos/bulk_ship.py` — 待办页「一键发送」的雅虎侧。已打包（网页端发码、`qr_image_path` 非空）的
  `YahooShipRequest` 逐条走 App API `notify_yahoo_todo_shipped`（网页交易页没有可自动化的発送通知），
  先读 App 侧状态：已通知 → 只本地收尾；没有配送コード → 跳过。没配 App 令牌的账号整批判失败。
  `use_web/todos/units/todos_sync/bulk_ship.py` 把煤炉 / 雅虎两份账号列表合并后按平台分派。
- `use_yahoo/orders/batch_refresh.py` — 订单「更新状态」的雅虎实现（逐条重读交易页）。
  `OrderModel.find_for_batch_info_refresh` now takes `platform`; without it the Mercari
  `transaction_evidences` batch would pick up `z…` orders and open Mercari transaction pages that
  don't exist. With no account specified the endpoint runs **both** platforms and merges the stats.
- `use_yahoo/notifications/notice_sync.py` — `GET /api/v1/notices/personal`, same JSON shape and
  same `Yahoo*` kind policy as todos. It is also **the trigger for refreshing a Yahoo order**:
  Yahoo pushes no order-status events, so the 「取引完了 / 購入者が受取評価しました」 notice is the
  only prompt signal that a trade finished. A notice that is **newly `inserted`** (never `updated` —
  the API returns the full list every time, so keying on `updated` would re-read every old order on
  every tick) makes the sync re-read that order's trade page via `refresh_yahoo_order`, i.e. exactly
  the orders-list per-row 刷新. **The refresh set must be computed *before*
  `apply_yahoo_receipt_notices()` runs** (`pending_orders_for_completion`): that call flips the very
  same orders to `done`, so filtering "not settled yet" afterwards selects nothing and the refresh
  silently becomes a no-op. Both steps are kept because they give different things — the notice
  supplies `completed_at` (the trade page has no buyer-review timestamp), the page visit supplies
  the final 配送方法/運送番号/金額 and re-binds the outbound lines.
- `use_yahoo/orders/sales_history.py` — 販売手数料/送料/到手金額 live on a **different domain**,
  `salesmanagement.yahoo.co.jp/list` (shared Yahoo sales ledger, same login cookies). The 内訳
  `dl/dt/dd` is in the DOM even while collapsed, so no clicking. Runs at the end of order sync.
  Fees are **always the ledger's own numbers, never computed** — Yahoo's cut is not a clean
  percentage (2,850円 → 141円, not 5%'s 142.5). When a fee is zero (e.g. the 販売手数料0円 campaign
  shown as a banner on `/my`) Yahoo simply **omits the 販売手数料 row**, which is indistinguishable
  from "breakdown not read" if you only write what you find. The parser resolves that by
  arithmetic: 決済金額 present and 到手金額 == 決済金額 ⇒ genuinely no deduction ⇒ `service_fee = 0`.
  Books that don't balance write nothing and stay empty for the next run. `shipping_fee` gets no
  such zero-fill — a shipped ゆうパケットポスト order still shows no 送料 row and nets exactly
  amount − fee, i.e. postage is settled elsewhere, not free.
- `platform` columns on `on_sale_items` / `orders` / `todo_items` / `notifications` drive the 平台
  filter + tag on `/#/on-sale-items`, `/#/orders`, `/#/todos`, `/#/notifications`. Mercari writers
  set `'mercari'` explicitly; legacy rows with no value are treated as Mercari in every filter.

- `web_drive/listing/units/post_to_yahoo/` mirrors `post_to_macket/` and returns the **same result
  keys** (`submitted` / `submit_clicked` / `submit_uncertain` / `*_error`), so the task queue
  handler and frontend need no platform branches. Form URL: `paypayfleamarket-sec.yahoo.co.jp/item/add`.
- Dispatch happens in `use_web/web_drive/units/web_drive_handler/listing.py::post_to_market`, which
  looks up the account platform. Session reuse is total: `listing_automation_browser` gained
  `cookie_domains` so the same MITM + cookie-clone machinery clones Yahoo cookies instead of Mercari's.
- **Category**: both platforms are driven by a **button-position array** — see 商品类型映射 below.
  Yahoo's tree is unrelated to Mercari's and must be drilled to a leaf; positions are relative to the
  **full tree**, so `select_category` always clicks 「他のカテゴリから選ぶ」 first (the sheet opens on a
  「カテゴリはこちらですか」 recommendation list whose length varies with the 商品名). Missing positions →
  the listing is rejected up front with a clear 400.
  **The sheet's `li` list is not the option list.** Each level is preceded by a breadcrumb trail
  (「カテゴリ一覧」 + every level already chosen), rendered as `li` just like the categories, so a
  naive `querySelectorAll('li')[pos-1]` is off by *depth* — and the offset grows one row per level,
  which is why a position array counted off the visible buttons walks correctly for a level or two
  and then silently lands on a breadcrumb row. `el.click()` on a breadcrumb `li` is a no-op (its
  handler sits on an inner element), so the level doesn't even change and the error surfaces only
  at the last position. `_CATEGORY_NTH_JS` drops the leading rows matching
  `CATEGORY_NON_OPTION_TEXTS` + the walked path — a *prefix* scan, not a global filter, so a child
  sharing an ancestor's name survives. Enumeration and clicking go through that same function, so
  the 「当前可选（按位置顺序）」 list in an error **is** the position numbering.
- **Category catalog**: a hand-maintained catalog of Yahoo leaf categories lives in table
  `yahoo_category_mappings` (id + 3 levels + leaf name + full path), served by
  `use_web/system/yahoo_category_mappings/` with server-side pagination/search because the tree is
  large. **Backend-only now** — the frontend page was removed, so nothing in the UI reads it, and
  the 商品类型映射 page never did (positions, not names, drive the automation). (Auto-scraping
  Yahoo's `/api/v1/categories/{id}/children` was tried and dropped: the endpoint returns
  intermittent 500s under any sustained crawl, so the collected tree came out badly truncated.)
- Yahoo!フリマ has no 送料負担 (always seller) and no auction; 送料負担 is hidden in the listing dialogs
  (`useListingPlatform.js`) and ignored by the backend for 即购.
- **Yahoo account + 販売形式「拍卖」 lists on ヤフオク! instead** (`web_drive/listing/units/post_to_yahoo_auction/`,
  dispatched in `web_drive_handler/listing.py::post_to_market`). A different, server-rendered form with
  stable `name`/`id`s (measured 2026-12): category is a single **ID** (`product_type_category_mappings.yahoo_auction_category_id`),
  preselected via `/sell/jp/show/topsubmit?category=<ID>` → `#updateCategory`; the description is a rich-text
  iframe written only through the page's global `editor.SetHTML`; 「確認する」 only reaches `/show/preview`, whose
  validation errors (e.g. category-specific required fields like グレーディング) abort as *not submitted*, and
  `#auc_preview_submit_up` is the real submit. 配送方式 / 终了日时 (today+1..7 days, hourly; day 7 only up to the
  current hour) / 即決価格 are dialog-only (`YahooAuctionFields.vue`), **not stored on inventory** — so 售出补挂
  on a Yahoo account always relists as 即购 (`auto_relist.py`). The completion page (measured, u1255892009) reads
  「出品手続きが完了しました」 on `/sell/jp/config/submit` and links `/jp/auction/<aID>`, which goes into
  `result.auction_id`; anything else after the click is `submit_uncertain` (reservation kept). There is **no ヤフオク on-sale / order
  sync** — the Yahoo on-sale sync reads Yahoo!フリマ's `/my/item/selling` (whether that page lists auctions is
  unverified); if it doesn't, an auction never binds back to inventory and its listing reservation is freed only by
  the 6h TTL, while the auction is still live.
- **配送方法 is an inline radio list, not a sheet**, and its state must be read from
  `input[type=radio]:checked` — `SHIPPING_VENDOR_RADIO` maps `rakuraku`→`YAMATO` /
  `yuuyu`→`JAPAN_POST` (the radio `name` *is* the carrier enum); other values keep the page default.
  Never decide the current carrier from text: both carriers' names and fee tables sit in the DOM at
  once, so "is the target string in this row's text" is always true and the switch silently never
  happens. The two radios also have *different* names, so they are not a native exclusive group —
  React does the unchecking — which is why the check reads **every** checked name and demands
  exactly `[target]`; taking the first checked one makes "React ignored the click" look like success.
- **Field rows are `span` + a `必須` badge + a separate trigger box**, with that field's closed sheet
  living inside the same row. So locating a field walks: name element (a `<label>` if there is one,
  else the matching text leaf, badges normalized away) → nearest ancestor that also holds a trigger →
  within it, the first candidate's deepest same-text node. Each half of that is load-bearing: the
  outermost candidate is a wrapper whose handler never fires (clicks only bubble *up*), while the
  deepest candidate overall lands inside the row's own closed sheet. Reading the trigger as "the
  row's first `<p>`" picks up the field *name* instead, and then 分类 reports itself selected after
  the first level and silently lists under the wrong category.
- The page is React-controlled: values must be typed (not set via DOM setters) and **committed on
  blur** — the price only reaches state after blur.
- **A selection sheet's open/closed state is only legible as "can this layer be clicked right
  now"** — measured live at 1280x800, not inferred. Desktop renders each sheet as a *centered
  modal* that, when closed, is still `position: fixed`, still 600x536, still `opacity: 1` and
  `visibility: visible`; the one thing that changes is `pointer-events` (`none` ↔ `auto`). The
  mobile bottom-sheet layout is the one that hides by moving off-viewport (`bottom:-100dvh`
  historically, `bottom:0` + `transform: translateY(calc(100% + 1px))` now). **Both variants sit in
  the DOM at once** (`sc-91807614-12` / `-13`, one picked by media query), and on desktop the copy
  carrying the inline `bottom` is precisely the `display:none` mobile one — so hunting for inline
  `bottom: 0` finds only the hidden variant and reports an open sheet as closed, which hangs every
  sheet-backed field. `_SHEET_PRELUDE` therefore decides it by hit-testing: `position: fixed`,
  `pointer-events` not `none`, a real on-screen rect, and `document.elementFromPoint` at the
  layer's own centre landing inside itself. That last clause is also what drops the full-screen
  backdrop, which flips to `pointer-events: auto` alongside the panel — its centre hit-tests to the
  panel stacked above it. Same predicate ported to `yahoo_trade/units/_page.py` (not yet exercised
  there); a fixed action bar still needs its own text-based exclusion, since it passes all of the
  above.

### Task Queue (`src/task_queue/`)

All **heavy Mercari automations** run as background tasks instead of blocking the HTTP request.
The frontend submits and returns immediately; progress is watched on `/#/tasks`.

Queued operations (see `registry.py` for the authoritative list): inventory listing; orders
update-list / update-status / single-row refresh; on-sale sync / full-update / revise / delist /
suspend / resume; purchases sync + single-row detail refresh (`purchases.sync` /
`purchases.refresh_one`); todos sync / bulk-review /
bulk-confirm-ship / shipping-QR /
confirm-cancellation / return-address / send-message / send-reaction / change-shipping (已打包「更改发送」：煤炉作废发货码后按新尺寸·发货地重新出码；雅虎发码后只能换発送場所，换完读回该场所的码并记 `shipped_location`); the account
card's 同步数据 (`account.sync_data`); 一键修改发货时效 (`system.shipping_duration`, see below); and
确认后隐藏商品 (`system.profile_hide`, see below; switched per shop account); and 派送数据收集
(`system.delivery_geo`, auto-enqueued, see delivery_destinations).
**Batch revise is not a separate type** — the frontend
submits N `on_sale.revise` tasks, so closing the page no longer aborts halfway.

**The ゆうパケットポスト 扫码照片 never leaves this server.** Both platforms decode it with
zxing-cpp **at enqueue time** and carry the decoded text in `payload.qr_text`; the photo is only
kept as evidence while the row is 发货中/失败. Yahoo turns that text into the material code
(`parse_material_code`); Mercari feeds it to its own scanner page through
`wait_shipping/qr_inject.py`, in two layers, both fed by the same text:
(1) a **`BarcodeDetector` stub** installed alongside `_FAKE_CAMERA_JS` — *before* page scripts run,
via `add_init_script` + `evaluate`, because the scanner feature-detects on mount. Windows Chromium
has no native `BarcodeDetector`, so this is an addition, not an override, and whether メルカリ
actually uses it is **unverified** — `window.__qrInjectDetectCalls` is reported back as
`scan.detect_calls` precisely to settle that. Its `detect()` must resolve `[]` (never throw) before
a result is set, or the page treats it as a camera fault and ends the scan.
(2) fallback: the same text **re-encoded** into a clean QR (`qr_photo.encode_qr_data_url`) and
pushed through the existing virtual camera — deterministic where a photo could be blurred or
glared. `scan.via` records which layer won. `MERCARI_QR_INJECT_RESULT=0` disables layer 1.
Tasks queued before `qr_text` existed still fall back to feeding the original photo.
`todo_items.ship_qr_text` keeps the decoded text **even on success**, when the photo is deleted —
it is then the only local record of which code shipped.
If Mercari reads the code but **rejects** it (error dialog, e.g. 「この2次元コードはすでに別の取引で登録、発送されているため利用できません」),
`qr_scan.push_remote_camera_frame` reports it as `error` (never `done`), both scan layers stop at once, and the
task fails with `describe_scan_error`'s reason, saved to `todo_items.ship_qr_error` (cleared by `mark_shipping`)
and shown in the 待发货 list / 处理 dialog. The dialog's DOM is unverified live: any visible
`role=dialog` whose text looks like an error, plus a body-text match on that one known phrase.

**退货申请的阶段 (`transaction_detail/cancellation.py`)** — a `CancellationRequested` todo is two
different pages depending on `transaction_evidences/get` → `cancel_request.status` (verified live,
m83007936499): `wait` = buyer just asked, the page shows 「同意する / 同意しない」 (testids
`transaction:cancellation-accept-button` / `-decline-button`, 24h or the request lapses); `approved` =
the 「返送された商品を受け取った」 section. 「确认签收」 on a `wait` page just fails with "button not found",
so the form's steps are gated on `todo_items.cancel_request_status`, written by every detail fetch of a
退货 todo — both 退货 kinds are in the post-sync precache for exactly this. Unknown status → the form
fetches it on the spot. **Every 退货 step runs from the 处理 dialog's 退货表单**
(shared with the `CancellationRequestApprovedSeller` todo; rows and cards have no direct action):
同意退货申请 (reason / return method from the cached `cancel_request`) → 返品先住所 (anonymous return
only; submittable on the 申请 todo once `approved`, since Mercari only sends the 退货地址 todo on the next
sync) → 确认签收. 确认签收 stays locked until the earlier steps are done: Mercari shows
「返送された商品を受け取った」 the moment the request is approved, so clicking it early refunds before the
goods are back. `return_address_submitted_at` is per trade, not per row —
`return_address.propagate_return_address_submitted` copies it to the sibling 退货 todo (run on submit and
on every todo sync). Once it is set, the 退货地址 row is a duplicate and the list hides it
(`todos_query._RETURN_ADDRESS_DUP_COND`) — at read time and only while the 申请 row is still active, so
if Mercari drops the 申请 row the 退货地址 row reappears and 确认签收 still has a home. Completing
确认签收 soft-deletes both rows of the trade. Its agree step (`todos.accept_cancellation`, feature `todos:cancel_accept`)
clicks 同意する → the same `transaction:accept-cancellation-dialog` the receipt flow uses, and succeeds
only when a re-captured evidence shows the status left `wait`; it refuses to click at all if it can't
read the status first. The decision stays manual — sync never accepts anything. 同意しない (`cancellation_decline.py`) rides the same task type with `payload.decision='decline'` + `reason_text`. Read from Mercari's JS bundle (not run live yet): the button **navigates** to `/transaction/{id}/cancel/reject` (a 「キャンセルに関するお問い合わせ」 form), takes a ≤140-char reason (`detail-of-inquiry`), confirms via `dialog-action-button`, and the request becomes `escalation` — i.e. declining hands it to Mercari support. Success = re-opened transaction page reads a status other than `wait`. **Seller-initiated cancel** lives on the 订单 page's detail dialog (「取消交易」, feature `orders:cancel_trade`, `use_web/orders/units/orders_cancel.py`), not in the todo dialog. On Mercari it is only a **cancel request** the buyer must agree to: `use_mercari/order_cancel.py` drives the transaction page's 「この取引をキャンセルする」 → `cancel-transaction-confirm-dialog` → `cancel-transaction-wizard` (reason list read live first via `/cancel-reasons`, detail ≤140, `wizard-page-3` 返品しない, `wizard-page-4`) → `cancel-request-dialog` (from the JS bundle, `POST /transactions/create_cancel_request`; **not run live yet**). Order and todos are left alone until the buyer agrees and sync brings it back.

**退货的返品先住所 (`todos.return_address`, `transaction_detail/return_address.py`)** — after a
cancellation is approved (`kind=CancellationRequestApprovedSeller`) the seller must enter a return
address within 24h, and the form is **not on Mercari**: 「返品先住所を入力する」 → 「「返品くん」に移動する」
opens a **new tab** on the third-party `mercari-anonymous-return.henpin.co` (signed, expiring URL — only
reachable by clicking through). Three steps there: 同意事項 → 開始する, 返品商品の確認 (3 boxes) → 次へ,
then the address form → 返品手続きを完了する. Its checkboxes are `button[role=checkbox]` (the sibling
`input` is a shadow; `check()` on it does nothing), 都道府県 is `button#province` + a hidden native
`select`. The address comes from `shop_account_return_addresses` (one row per account, edited in the
account dialog; saving normalizes but never rejects, `return_address_settings.validate` gates execution).
Every field is read back before submitting and any mismatch aborts — 返品くん says an anonymous return
can't be re-sent. Success = a 2xx POST to 返品くん's `/api/` **and** the page showing
「返品手続きが完了しました」 (verified live, m97029923903). It then sets
`todo_items.return_address_submitted_at` (not in the sync upsert columns, so sync never clears it); the
todo is not soft-deleted because the same row still owes the 確認签收 step, and a second fill is refused.
The popup opens blank first — wait for its URL to reach `henpin.co`, not just for `domcontentloaded`.

**Anything that runs inside the todo 处理 dialog's `__todo` browser session must be registered
in `_BROWSER_HOLDING_TASKS`** (`todos_sync/actions.py::close_detail_browser`) — the frontend
closes that dialog right after enqueueing, and the close call would otherwise pull the session out
from under the pending task. The flip side: those endpoints all pass `suppress_idle_close=True`
(they were written for a multi-request HTTP flow), so with the frontend's close suppressed the
handler has to close the session itself once it's done — see `handlers/todos.py::_close_todo_browser`.
`todos.send_reaction` additionally dedups per `todo_id` for **correctness**, not just anti-double-click:
`reaction_index` counts "buyer messages with no reaction yet", so a second queued reaction would be
computed against a list the first one is about to shift.

`account.sync_data` dedups **per account** (`account.sync_data:{id}`), so different accounts can
each hold a queued sync while one account can't be double-queued. Its handler waits on the global
`sync_lock` via `begin_waiting` rather than 409-ing, and converts the `HTTPException` that the
shared `*_core()` raises for a disabled/missing account into a plain error so the task row shows
the message instead of `404: …`.

- **One worker per execution lane** (`worker.py`; lanes in `registry.LANES`): serial within a lane,
  parallel across lanes. **The lane is decided at enqueue and stored in `task_queue.lane`**
  (`lanes.resolve_lane`); rows from before the column existed are NULL and fall back to
  `lanes.legacy_lane` (fixed lane, else `mercari`) — `lanes.lane_clause` is the one SQL 口径 for
  claim / list filter / `has_active_tasks(lane=)`.
  - **Browser automation is split by platform: `mercari` and `yahoo`.** Within Mercari it stays
    strictly serial even across accounts — MITM writes one global *latest* file per endpoint with no
    account in the URL (todolist, notifications, `shipping/get_info`, transaction messages, and the
    request-header captures in `capture_json_path`), so two Mercari accounts side by side would read
    each other's responses (or replay the other account's auth). Yahoo code reads no MITM capture
    file (the addon only parses Mercari hosts), which is what makes the Yahoo lane safe.
  - **Platform resolution order**: `TaskSpec.platform` (type is single-platform: 一键好评, 确认后隐藏)
    → `account_id` (`submit` already resolved `account_key`) → `todo_id` → `order_no` →
    purchases `item_id` → payload `platform` (一键修改发货时效). Nothing found = an all-accounts task,
    which goes to **`mercari`**: its Mercari part must serialize with other Mercari tasks; its Yahoo
    part may overlap the Yahoo lane, still guarded by the per-account browser serial queue and the
    global `sync_lock` (the same footing as the auto-fetch loop running beside the worker).
  - **`sync_lock` is still global**, so a Yahoo-lane sync waits for a Mercari-lane sync (and vice
    versa); only non-sync work truly overlaps. **`listing_lock` is per platform**
    (`hold_listing_lock(platform=)`) — the listing profile is per account and an account has one
    platform, so Mercari and Yahoo listings run side by side.
  - Listing's follow-up on-sale sync checks "other listings still active" **in its own lane only**:
    checked globally, the last listings of both lanes finishing together would each see the other
    and neither would enqueue the sync.
  - Non-browser lanes: `delivery` (`system.delivery_geo`, plain `requests`) and `local`
    (`system.barcode_history`, CPU in `to_thread`), set via `TaskSpec.lane`. A new task type defaults to
    the platform lane — a wrong independent lane means cross-read captures, a wrong browser lane is
    merely slower. Handlers must not block the event loop (all lanes share it).
  - Each task row carries `lane`; `/tasks/stats` adds `lanes[]`, `/tasks?lane=` filters. Anything that
    needs "no task running" (DB hot-switch) must use `worker.running_ids()` — there can be several.
- Handlers (`handlers/`) are thin: they unpack the payload, bridge progress, and call the
  **existing** business functions. Automation logic was not moved.
- Endpoints that used to hold `sync_lock` now expose a lock-free `*_core()`; the HTTP entry keeps
  409-on-conflict while handlers use `sync_lock.begin_waiting()` to **queue** instead of failing.
- `progress.py` copies the existing in-memory `*_progress` stores into `task_queue.progress_label`,
  so deep automation code needed no changes.
- **Duplicate submission is blocked server-side** by two unique indexes: `client_token`
  (one click = one task, immune to double-click/retry) and `active_dedup_key` (nulled on terminal
  state, so one "update list" at a time).
- **Listing reservations** (`reservations.py`): enqueueing a listing immediately increments
  `inventory.pending_listing_qty`, so 可上架 drops at click time and over-listing is impossible.
  The reservation is held until on-sale sync binds the new item (`_adjust_on_sale` → `consume`),
  released only when a listing is *confirmed* not submitted, with a TTL sweep
  (`TASK_LISTING_RESERVATION_TTL_SEC`, default 6h) as backstop. An unexpected crash **keeps** the
  reservation — under-listing is recoverable, duplicate listing is not.
  **`use_mercari/auto_relist.py` (售出即补挂) submits `inventory.listing` tasks rather than calling
  `post_to_market` itself**, precisely so its over-listing guard is this same DB-persisted
  reservation. It used to keep its own in-process dict (`_unsynced_relists`, now deleted) that
  recorded a relist only *after* the automation returned — a restart in the window between posting
  and the on-sale sync binding it lost the count and the next sale relisted the same item again.
  Anything else that wants to list must go through the queue for the same reason; there is no
  second ledger to keep in sync.
- Ordering: since the browser lane is FIFO, a sync task submitted after listings naturally waits for them.
  `mercari_auto_fetch_loop` additionally defers while listing tasks are queued (max 30 min).
- On restart, `running` tasks are marked failed but their listing reservations are **kept**
  (released only by the TTL sweep) — a hard crash cannot tell whether 出品する was already
  clicked, and browser automation is never auto-retried.

**卖家删除商品评论** (`get_notifications/item_comment/item_comment_delete.py`, comment dialog): the item page's comment row has a delete icon → `confirm-delete-comment-dialog` (buttons [削除, キャンセル]) → POST `/comments/seller_delete`. The DOM carries no comment id, so the row is located by its normalized text and must match **exactly one** row; success = re-captured `items/get` no longer has the comment (or shows it as seller-deleted: `user.status=dead`, empty name). Not run live yet; behind the mobile-aligned-UI flag the icon may sit in an overflow menu, in which case it fails loudly. The orders page's reply box dispatches on `orders.platform`: Yahoo orders go through `web_drive/yahoo_trade.send_yahoo_trade_message` and a send that can't be confirmed is a 400 (the Mercari sender would open `jp.mercari.com/transaction/z…`). The PayPay balance endpoint needs `shop-accounts:edit` (the group's GETs are otherwise open to everyone). Mercari's own balance (`/v1/get_balance`, Merpay) and replies to 事务局 messages (`help.jp.mercari.com/cases`, a separate app) are **not** implemented.

### 一键修改发货时效 (`src/bulk_shipping_duration.py`)

系统配置页的另一个整批操作：把「平台 / 账号」范围内**全部**在售商品的 発送までの日数 改成
同一个值。和在售页的批量修改是同一件事的两个尺度（那里一次最多勾 10 件）。执行体是任务队列的
**一条** `system.shipping_duration` 任务（不是 N 条 `on_sale.revise`）——限速循环必须由同一个循环控制。

- **不含第二份平台分支**：单件走 `revise_on_sale_item`，它已按 `shop_accounts.platform` 分派
  煤炉 / 雅虎，并把煤炉的 `1/2/3` 映射成雅虎枚举。商品按账号分组：**组间并发**（各账号的浏览器/串行队列
  本就互不相干），**组内逐件**，每件之间随机等待 `BULK_SHIPPING_DURATION_ITEM_DELAY_MIN_SEC` ~ `..._MAX_SEC`
  （默认 30/90 秒）——限速按账号计，因为被平台盯上的是单账号的连续快速操作。sleep 同时是取消点。
  注意整条任务会长时间占住任务队列的浏览器通道。
- **范围含 `status='stop'`**：两个平台的编辑页在暂停出售状态下同样能改该字段，漏掉它们会让
  「一键」名不副实。拍卖商品**一起改**（与在售页批量改价禁选拍卖的口径不同，那条限制是为改价）。
- **幂等靠本地 `shipping_duration_id`**：目标集合每次只取「本地时效 ≠ 目标」的行，所以修改成功后
  必须回写本地——煤炉在 `revise_order._update_local_on_sale_item`，雅虎在
  `yahoo_item/units/item_edit.py`（原先只回写 名称/说明/价格，时效缺失，会导致每轮重跑同一批
  雅虎商品）。`shipping_from_area_id` 在雅虎侧仍未回写，改发货地区时同样会重跑。
- 件数由 `preview()` 纯 SQL 算（`pending` 含从未同步过详情、时效为空的行），前端改筛选即刷新；
  `pending=0` 时 POST 不入队直接返回。

### 确认后隐藏商品 (`src/profile_hide.py`)

**店铺账号上的开关**（账号弹窗「自动获取」一栏，仅煤炉）：煤炉订单 `done` 满 24 小时后，打开 `jp.mercari.com/item/{id}` 点
「プロフィールから非表示」，重新加载后读到「プロフィールに表示」才算成功
（`web_drive/profile_hide/`；一进页面已是「プロフィールに表示」= 已隐藏，**绝不再点**，那会改回显示）。

- **按账号生效**：开关 = `shop_accounts.profile_hide_since`（开启时刻，NULL = 关），随账号表单保存；
  店铺账号页「一键暂停同步」会把它连同历史标记一起清掉，正在跑的那批在下一件之前停下（`_still_enabled`）。
  旧的全局 `[config]` 键 `profile_hide_since` / `profile_hide_history` 由启动迁移 `migrate_legacy_switch` 搬到各煤炉账号后删除。
- **两个范围，一个候选集口径**：自动只处理「完成时间 ≥ 该账号 since − 24h」的订单，开关一开不会把上千条历史订单全排进浏览器；
  账号弹窗「处理历史数据」置 `shop_accounts.profile_hide_history=1` 去掉该账号的 since 限制，该账号候选集清空后自动撤掉。
  完成时间 = `COALESCE(completed_at, order_updated_at, order_date)`——大量历史订单没有 `completed_at`。
  卖家须有启用中且开关开启的煤炉账号，否则不进候选集（免得每轮空跑一条任务）。
- **分批续排，不做长任务**：`system.profile_hide` 每条只处理 `PROFILE_HIDE_MAX_PER_RUN`（30）件，
  由自动获取循环每 tick 调 `maybe_enqueue()`（10 分钟节流、去重键防重复）续排——浏览器通道串行，
  整批历史做成一条会把同步堵上数小时。同账号每件随机等 `PROFILE_HIDE_ITEM_DELAY_MIN_SEC`~`MAX`（10/30）。
- 记账在 `orders.profile_hidden_at` / `profile_hide_failures` / `profile_hide_error`；失败 3 次退出候选集，
  账号弹窗「重试失败」按账号清零。只做煤炉。

### Auxiliary Subsystems

Three self-contained features that are easy to miss because nothing else depends on them:

- **Image search** (`use_web/inventory/image_search/`) — DINOv2-small, **fp32** ONNX, CPU-only, CLS
  token as the 384-d vector. Replaced CLIP ViT-B/32 int8: this is instance retrieval ("the same item"),
  not semantics, and on simulated re-shot photos of the real inventory Top-1 went 84.7% → 96.7%.
  Don't swap in a quantized DINOv2 — dinov2-base int8 measured back down at 85%. The three thresholds in
  `search_handler.py` are calibrated to this model's score distribution; re-calibrate on any model change.
  `_preprocess` applies `ImageOps.exif_transpose` first — ~half of the inventory photos carry EXIF
  orientation 6/8, and without it they were embedded lying on their side. The ~88MB weight file is **not in the repo**: it is downloaded on first use into
  `backend/models/` (HuggingFace, with an hf-mirror fallback for CN networks). The model is a lazy
  singleton, so not using image search costs nothing. `MODEL_NAME` is stored on each row in
  `image_embeddings` — changing the model automatically invalidates and rebuilds old vectors. A
  background thread reconciles the index at startup (`IMAGE_SEARCH_AUTO_INDEX=0` disables).
- **AI listing text** (`ai/deepseek_client.py`) — OpenAI-compatible chat completion that returns
  strict JSON `{"title", "body"}` in **Japanese**, capped at 40 / 900 chars to match the inventory
  form. API key, model, and base URL live in the `[config]` table (`ConfigEntryModel`), not in env
  vars. The default `deepseek-chat` is text-only; sending the main product image requires switching
  to a vision-capable model in the system settings page.
- **mercari-proxy** (`mercari_proxy/`) — a **Node** reverse proxy (`server.js`, derived from
  github.com/Gosoki/mercari-proxy) run as a managed subprocess on its own HTTPS port (default 9610).
  Its purpose is a genuine secure context, which Mercari's DPoP requires.
  `register_injection` pushes an account's cookies into the Node process's memory behind a one-shot
  token; the user then hits `/__boot?token=…` to have them written into their own browser.
  **It serves both marketplaces, so the upstream is per-request state, not a process constant.**
  A browser cannot be handed a cookie for a domain we don't own, so Yahoo has to land through the
  same same-origin reverse proxy as Mercari — only the upstream and the domain-rewrite regex differ.
  `server.js::SITES` holds one entry per marketplace (`host` + `reSrc`); `/__boot` writes the chosen
  key into the `__mp_site` cookie and every later request reads it back via `siteOf(req)`, because a
  root-relative `/item/xxx` carries nothing else to say which marketplace it belongs to. An unknown
  `site` on `/__inject` is a **400, never a fallback** — silently defaulting would post Yahoo cookies
  at Mercari and surface as "injected N cookies" with no login and no error. `/__boot` also expires
  every cookie already in the browser before writing the new set: leftovers from the previous account
  or marketplace otherwise compose a half-old session, and would ride along to the other upstream.
  **Cookies are not the whole login**: Mercari keeps its access token in `localStorage`
  (`authTokenData` + `signIn`) and uses it as long as it hasn't expired, so swapping cookies alone
  still showed the previous account. The injected client script therefore moves the marketplace's
  `localStorage`/`sessionStorage` under its own `__mp:` namespace and wipes that namespace before any
  page script runs whenever the ticket changed — every `/__boot` signs a new ticket (random segment),
  and the page gets a hash of it as `GEN` (never the ticket itself: it is HttpOnly), compared with
  `__mp_gen`. The namespace matters through the portal, where that storage is the portal's
  per-(user, card) slice **shared with this SPA** (its JWT lives there): only `__mp:` keys are wiped
  — except "already seen" flags (`KEEP` = /seen|shown|showed|hasChosen/i, e.g.
  `mercariDaysSeenDialogPromotionName`, `hasSeenLanguageSwitchModal`), or every Cookie 访问 replays
  every campaign / language popup as for a new visitor,
  (the wrapped view is not a real `Storage`, so the script also patches `StorageEvent` — Mercari saves
  its token with `new StorageEvent({storageArea: localStorage})`, which otherwise throws and skips
  `signIn=true`: header stuck loading on the first visit until a reload),
  and marketplace JS no longer sees the SPA's keys. Works whether the portal's storage wrapper ends up
  inside or outside this one. The button is labelled 「直接访问」 (it used to be 「Cookie 访问」).
  **Several accounts can be open at once: one path slot per account, `<BASE>/__acct/<slot>/…`**
  (`splitMount`). Cookies are keyed by host, not port, so the only way to keep two logins apart on
  one proxy origin is Cookie `Path`: the ticket, `__mp_site`, injected and upstream cookies all get
  `Path=<BASE>/__acct/<slot>`. 直接访问 uses slot = `account_key` (`mercari_{id}`); proxy login uses a
  throwaway `login-<hex>`; `boot_path(token, slot)` builds the URL, and a `/__boot` hit on the wrong
  slot is 302'd to the right one without spending the token. Keeping the page *inside* its slot is
  the hard part — the page believes it sits at the upstream root, so every root-relative URL would
  leave the slot (403, no ticket there): the server prefixes root-relative `src/href/action` in HTML
  and `Location`; the client script prefixes same-origin fetch/XHR (incl. `URL` objects, which Next's
  RSC fetch passes), `pushState`/`replaceState`, full navigations via the Navigation API `navigate`
  event, forces `document.cookie` / `cookieStore` writes to `path=<slot>` (Datadog writes via
  `cookieStore`), and prefixes IndexedDB and `BroadcastChannel` names with the slot (Mercari's
  `auth-sdk` keeps its DPoP key in IndexedDB and syncs login across tabs); Service Worker
  registration is refused (its scope is the whole origin). Anything that still slips out unprefixed
  is 307'd back by `slotFromReferer`. `Next-Url` has the slot stripped and a
  `next-router-state-tree` containing `__acct` is dropped (same reason as the portal prefix).
  Slot storage namespace is `__mpa:<slot>:` with gen key `__mpa_gen:<slot>` — deliberately not
  under `__mp:`, which the legacy root mount wipes. `parseCookies` keeps the **first** of duplicate
  names (browsers send the longest Path first), and a slot boot also expires same-named cookies at the
  root path left by the old root mount. Requests without a slot still work as the old root mount.
  Verified anonymously (two slots side by side, navigation, reload, `location.assign`); not yet with
  two real logins, and Yahoo (pages router reads `location` for `asPath`) is untested under a slot.
  **`/__boot` writes only printable-ASCII cookies** (`asciiOrNull`); the rest are skipped. Yahoo's
  page scripts store raw Japanese in some cookies (search history and the like): written as-is,
  Node throws `ERR_INVALID_CHAR` and the whole boot becomes a 502, which Cloudflare replaces with
  its own branded page, hiding the reason; written as UTF-8 bytes, the portal's httpx stores it in
  its client cookie jar and then crashes (500) encoding the Cookie header while preparing the
  redirect's next request. Login cookies are server-set ASCII on both marketplaces.
  **代理登录（`use_web/shop_accounts/units/shop_accounts_proxy_login.py`）把这条反代反过来用**：
  新增账号 / 重新登录 / 雅虎 App 登录默认不再在服务器上开浏览器。`/proxy-login/start` 推一个不带 Cookie
  的 token（`runner.register_login`：`capture` id + 站点自己的 https 起始页），`/__boot` 额外下发
  `__mp_cap`，此后经代理的每个上游响应的 Set-Cookie 按**原始** Domain/Path/过期记进 `captureStore`
  （发给浏览器的那份被改写过，原始属性只有这里有）；App 授权 302 到 `yj-paypay-fleamarket:` 的那一跳
  由代理截下、回一页「登录完成」。后端轮询 `/__capture`（环回 + 内部密钥）：煤炉看 `authProbe`
  （只有登录后才 200 的接口回了 200——煤炉没有单独认得出登录态的 Cookie），雅虎看 `T`/`Y`；
  完成后 `import_cookies` 写进 profile（新增账号写 prepare 并先清空，之后照旧 获取基础信息 → 保存 →
  改名；重新登录写主 profile），App 则 `oauth.finish_authorization` 换令牌。**只搬 Cookie 够用**：
  煤炉页面没 token 时拿 `auth.mercari.com` 的 `op_sess` 静默重新授权，DPoP 密钥由服务器浏览器自己生成。
  `document.cookie` 写的不经 Set-Cookie，不在抓取之内。抓取元数据（PKCE verifier 等）只在后端进程内存，
  与代理票据一样随后端重启作废。服务器开浏览器的旧方式保留为弹框里的「服务器登录」。
  **未实测**：煤炉登录若出 reCAPTCHA（google.com，不在 SITES 里）经代理能否通过。
  **`/__boot` also splits its `Set-Cookie` lines across a chain of 302s** (`?cont=<one-time id>`,
  `BOOT_CHUNK_BYTES` + a per-line allowance for the portal's Path rewrite). In one response, a browser
  that had built up dozens of cookies under the card path (each needing a clear line), plus Yahoo's
  KB-sized login cookies, overflowed the front proxy's response-header buffer → 502 behind the portal,
  and only in a used browser, never a fresh one. Ticket + site cookie go in the first batch.
  `Secure` is attached iff the proxy is on https — without it the browser silently discards
  `__Secure-`/`__Host-` prefixed cookies, and with it (on an http fallback) it discards all of them.
  **There is no source-address filtering** — the Cookie 注入 button builds its boot URL from
  `window.location.hostname`, so a user browsing the SPA from another machine hits the proxy at the
  server's LAN IP; it binds `0.0.0.0` and lets loopback, LAN, public, nginx and the portal through
  alike (the old loopback+LAN-only `isAllowedClient` and `MERCARI_PROXY_ALLOW_LAN` were removed: behind
  nginx or the portal the peer is always a local address, so it never protected a published proxy
  anyway). Only `/__inject` and `/__ping` stay loopback-only, on top of `x-internal-secret`.
  **Opened through the portal's 整站 proxy** (SPA at `/api/proxy/<card>/__portal__/http/127.0.0.1:9600/`),
  the button sends the boot through the **same card and host, with the proxy's port**
  (`…/__portal__/https/127.0.0.1:9610/__boot?token=`) — the portal allows any port on the card's own
  host — and `boot_url` is ignored in that case. Three things make the double proxy work, each load-bearing:
  `toProxyUrl` emits **root-relative** `/__p/<host>/…` (the portal folds root-relative HTML attributes
  and `Location` under the current upstream; a `//127.0.0.1:9610` form only works while the portal
  recognises that host — `localhost` it doesn't); the injected client script prefixes
  `location.host + <portal prefix>` (`PORTAL_PREFIX_RE`, read once at load), so its URLs are already
  under the portal mount and the portal's own hook leaves them alone in either wrapping order; and
  `Next-Url` is stripped of that prefix / a `next-router-state-tree` containing `__portal__` is
  dropped — the portal does this itself only for cards whose host is Mercari, not for this one.
  The injected marketplace cookies then live under the card path, so they also ride along on the
  SPA's own API calls through the portal, and marketplace JS runs same-origin with the SPA.
  What gates the proxy is the **injection session ticket**: `/__boot` swaps the one-time token — obtainable
  only by a user authenticated to *this* system — for an HMAC-signed `__mp_sess` cookie, and every
  other path (including `/__p/` and the `/__pws__/` WebSocket upgrade) 403s without it. The ticket
  **expires absolutely**: never renewed, never slid forward, capped at 1 hour
  (`MERCARI_PROXY_SESSION_TTL_SEC`; `runner.session_ttl_sec()` is the single 口径 and pushes the
  resolved value into the Node process). It is signed with `INTERNAL_SECRET`, so a backend restart
  also invalidates every outstanding ticket. Three things ride along with that gate, each
  load-bearing: CORS now echoes **only the proxy's own origin** — reflecting an arbitrary `Origin`
  next to `allow-credentials` handed every site on the internet read access to a logged-in
  marketplace session; `__mp_sess`/`__mp_site` are **stripped from the Cookie header before
  forwarding upstream**, so our own ticket never reaches Mercari; and `Secure` on both the injected
  and the rewritten upstream cookies is decided by `reqScheme(req)` (`X-Forwarded-Proto` first, the
  process's own scheme as fallback), because a TLS-terminating nginx leaves the Node hop plaintext
  while the browser is still on https — get that backwards and the browser silently drops every
  `__Secure-`/`__Host-` cookie, which looks exactly like "injected N cookies but still logged out". Binding to loopback while the frontend points at a
  LAN IP was the original bug: the tab just failed to connect, with nothing in any log.
  **Binding `0.0.0.0` costs a startup check that a loopback bind gave for free.** Windows lets
  `0.0.0.0:P` coexist with an existing `127.0.0.1:P`, and routes each connection to the most specific
  bind — so a stale mercari-proxy (backend killed without `stop_proxy`) keeps loopback while the new
  process gets the LAN, and neither errors. `register_injection` goes to loopback but `/__boot` comes
  from the LAN, so the cookies land in one process's memory and the boot token is looked up in the
  other's: "injected N cookies" followed by 链接已失效 or a logged-out page. The old `EADDRINUSE`
  check can't see this (nothing exits), so `start_proxy` now handshakes `/__ping` and compares the
  answering **pid** against the process it just spawned, aborting with both pids named when they
  differ. Never assume a listening port belongs to the process you just started.
  **`/_next/static/` is never proxied** (`STATIC_ASSET_RE`, server-side attribute rewrite *and* the
  client's element `src`/`href` hooks; `fetch`/XHR still proxy it): the browser loads those build
  assets straight from the CDN, and `crossorigin` is stripped from those tags (HTML, `setAttribute`,
  the `crossOrigin` setter) because the CDN's CORS only allows the marketplace's own origin. Proxying
  them leaves Mercari's Turbopack build blank with no error: its runtime keys a chunk both by the URL
  it requested (the original absolute CDN URL from the RSC payload) and by the executing `<script>`'s
  `src` attribute, so a rewritten attribute never resolves the request and the page never hydrates.
  Before spawning, `_kill_orphan_proxies` kills any `node <this server.js>` whose parent is gone
  (pid-reuse checked via create_time) — an orphan holds the old backend's secret, so it 403s the
  ping and the check above could never pass. One whose parent is alive is left alone.
  The self-signed cert already carries every local IPv4 in its SAN (`cert.py::_local_ips`), but it is
  generated **once** — if the host's IP later changes the browser shows a name-mismatch interstitial
  that has to be clicked through, or delete `backend/data/mercari_proxy/cert.pem`+`key.pem` to
  regenerate. Publishing over a **public** hostname *is* supported — nginx terminates TLS on its own
  `server` block, see `deploy/nginx-fmm.conf.example` — but HTTPS-only: the ticket and the
  marketplace cookies rely entirely on the transport for confidentiality. The self-signed cert still
  matters for direct LAN access, where nothing else supplies a secure context.
The **挂载子路径** setting (System 配置 → Cookie 注入域名, or `MERCARI_PROXY_BASE_PATH`)
  mounts the proxy under a subpath (`/mp`) of an existing origin instead, for deployments that
  cannot add a second `server_name` — the frozen .exe especially, where there is nowhere to set an
  env var. It is stored in **`system.db`**, not the business `config` table, because `start_proxy()`
  runs **before** `init_database()`; `system.db` is the always-SQLite bootstrap store and is
  readable at any point. Precedence follows the house rule for deployment switches: stored setting >
  env var > root mount. It must match the nginx `location` prefix verbatim (`proxy_pass` must not
  carry a trailing URI, or the prefix the Node side waits for gets eaten), and because `BASE_PATH`
  is handed to the Node child at spawn time, saving a change **stops the proxy** — the next Cookie
  注入 starts it again with the new value. `boot_path()` prepends it, so the 「Cookie 注入域名」 row
  stays origin-only and a path typed there is rejected with a message pointing at the right field. **Mounting on
  the SPA's own origin gives up the isolation the separate hostname exists for**: the proxy strips
  upstream CSP and injects a fetch/XHR-hijacking script, so marketplace JS — including
  attacker-controlled text such as buyer messages — becomes same-origin with the SPA and can read
  `localStorage.auth_token`, which never expires while `JWT_EXPIRE_HOURS=0`. `Path=/mp` on the
  rewritten upstream cookies does not help; Path has never been a security boundary. Note a second
  `server_name` costs **no extra open port** (nginx splits on the Host header on the same `listen`),
  so "only one port is exposed" is not a reason to choose the subpath.

## Environment Variables

**Backend**:
- `DB_BACKEND`: Database backend — `sqlite` (default) or `mysql`. The database layer is dialect-abstracted (`src/db_manage/dialects/`); all call sites write SQLite-style SQL (`?` placeholders, `[identifier]` brackets) and the MySQL dialect translates at execution time. Switching backends requires no call-site changes. **Backend selection precedence: the UI/`system.db` setting > this env var > default `sqlite`.** The active backend is normally managed from the UI (see below), which persists it to `backend/system.db`.
- `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_DATABASE` / `MYSQL_POOL_SIZE`: MySQL 8.0+ connection fallback settings (used when not configured via the UI; requires `PyMySQL`). The target database is auto-created on startup when privileges allow. Migrate existing SQLite data with `python -m tools.sqlite_to_mysql` (see that script's header).

**Database management UI**: System 管理 → 系统设置 (`/system/config`, view `views/system/SystemConfig`)
lets the user choose SQLite/MySQL, test the MySQL connection, and switch backends. Switching migrates all data from the current backend to the target (`src/db_manage/migrate.py`), persists the choice + connection params to the always-SQLite bootstrap store `backend/system.db` (`src/db_manage/db_settings.py`), then auto-restarts the backend. In MySQL mode, `system.db` (SQLite) retains only this bootstrap config; all business data lives in MySQL.
Backup is a separate module on the same page, **同步库** (`src/db_auto_sync.py`) — there is no
separate manual-backup target any more. 「立即同步」 saves the form and overwrites the target once
(that *is* the manual backup); with 自动同步 on it repeats every 30/60/120/360/720/1440 min. Both go
through `migrate.migrate` (drop → rebuild → copy → row-count check). The target (password included)
lives in `system.db`, not the business DB. A run holds
`sync_lock`; if it is busy the run is skipped until the next 30s tick, not counted as a failure.
"Target ≠ active DB" is re-checked on **every run**, since a hot-switch can land on it after saving.
Each run writes a `system_logs` row (category `database`).
- `JWT_SECRET`: Signing key (change in production)
- `JWT_EXPIRE_HOURS`: Token validity in hours. **Default `0` = never expires** — see Authentication Flow.
- `SSL_MITM_AUTO_START`: Set to `0` to disable mitmproxy (default: 1)
- `INTERACTIVE_BROWSER_AUTO_START`: Set to `0` to disable headed browser auto-start at boot (default: 0)
- `WEB_DRIVE_AUTOMATION_HEADLESS`: When enabled, all automation browsers (data fetch / startup pre-warm / MITM listing/delete/revise / mercari MITM capture) launch truly headless (silent, never shown in the foreground). Does NOT affect the manual "Open Browser" button on `/mercari-accounts` (always headed). **Default: 1 (headless).** Set to `0` to launch them headed+minimized for debugging.
- `WEB_DRIVE_MITM_MINIMIZED`: Set to `0` to keep MITM automation windows in the foreground; otherwise they are minimized to the taskbar. Default: 1. Has no effect when automation is headless (the default).
- `TASK_LISTING_RESERVATION_TTL_SEC`: How long a listing's 可上架 reservation may stay unclaimed before the task queue force-releases it and logs a warning (default 21600 = 6h). See "Task Queue" above.
- `MERCARI_ENABLE_DOCS`: Set to `1` to expose `/docs`, `/redoc`, `/openapi.json` (default: off).
- `CORS_ORIGINS`: Comma-separated allowed origins. Unset → `*` with credentials **disabled**; set → those origins with credentials enabled.
- `MERCARI_HOST` / `MERCARI_PORT`: uvicorn bind (defaults `0.0.0.0`, and `9601` in dev / `9600` when frozen).
- `MERCARI_FORWARDED_ALLOW_IPS` (default `127.0.0.1`): which peers may set `X-Forwarded-*`. uvicorn runs
  with `proxy_headers=True`; it serves TLS itself only in 网页访问方式 = `direct` (see Frontend
  server above). There are no `MERCARI_SSL_*` / `MERCARI_FORCE_HTTP` variables.
- `MERCARI_ACCESS_MODE` (`nginx` / `direct`): fallback for the 网页访问方式 switch when the UI hasn't set it.
- `MERCARI_AUTO_FETCH` / `MERCARI_AUTO_FETCH_TICK_SEC` / `MERCARI_AUTO_FETCH_INITIAL_DELAY_SEC`: Background sync loop toggle & cadence (first run is deliberately delayed ~180s to avoid contending with startup).
- `MERCARI_PROXY_AUTO_START` / `MERCARI_PROXY_PORT` / `MERCARI_PROXY_BIND_HOST` (default `0.0.0.0`) / `MERCARI_PROXY_UPSTREAM` / `MERCARI_PROXY_CERT_DIR`: Node reverse proxy (see Auxiliary Subsystems).
- `MERCARI_PROXY_BASE_PATH` (default empty = root mount): mount the proxy under a subpath such as
  `/mp` so it can share an existing hostname **and port** with the SPA. **The System 配置 page's
  「挂载子路径」 field wins over this** — it persists to `system.db` and is the only way to set this
  in a packaged .exe. Must match the nginx `location` prefix exactly. An unparsable value falls back
  to a root mount with a warning rather than handing the Node process a malformed prefix. Read the
  isolation caveat in Auxiliary Subsystems before using it.
- `MERCARI_PROXY_SESSION_TTL_SEC` (default **and hard cap** 3600): lifetime of the Cookie 注入
  session ticket, i.e. the longest a browser can hold a usable door into a marketplace login.
  Absolute — never renewed or slid forward — so the user re-clicks Cookie 注入 when it lapses.
  A larger value is clamped down rather than honoured.
- `IMAGE_SEARCH_AUTO_INDEX` / `IMAGE_SEARCH_MODEL_URL` / `IMAGE_SEARCH_THREADS`: image-search model download and indexing.
- `OCR_MODEL_AUTO_DOWNLOAD` (默认开) / `OCR_REC_MODEL_URL` / `OCR_DET_MODEL_URL`: 本地 OCR
  （`src/onnx_ocr/`，PP-OCRv5 mobile 识别 16.6MB + 检测 4.8MB，ONNX，从 ModelScope 下载到 `backend/models/`），
  框选识别条码的数字兜底与框选识别商品名称（中/日/英）共用。启动后后台下载，没下成则首次用到时再下。
  **刻意不用 easyocr**：打包的 exe 默认不带 easyocr/torch/cv2（`BUNDLE_OCR=0`），而 ONNX Runtime 本来就在；
  检测后处理用行投影代替 DB 轮廓（那要 cv2），输入都是人框出的一小块水平文字，够用。
- `MEMORY_RECYCLE_AUTO` / `MEMORY_RECYCLE_INTERVAL_SEC` / `MEMORY_RECYCLE_MIN_RSS_MB` / `MEMORY_RECYCLE_INITIAL_DELAY_SEC`: Periodic RSS trimming (`memory_recycle.py`) — this app runs for days with a browser attached.
- `PUBLIC_RATE_LIMIT` / `PUBLIC_RATE_LIMIT_BURST` (120) / `PUBLIC_RATE_LIMIT_RPS` (20): per-IP token
  bucket on the two **unauthenticated** image endpoints (`/inventory/image-thumb`,
  `/mercari-image`). Both make the server do real work (decode + write / outbound fetch + write)
  and the server binds `0.0.0.0` with `CORS: *`. Set `PUBLIC_RATE_LIMIT=0` to disable.
  It is a small in-process bucket — real abuse protection belongs at the reverse proxy.
  **A token is spent inside the handler, only on a cache miss** — not as a router dependency,
  which runs too early to know. A cache hit just returns a file that already sits under
  `backend/imges/`, and that whole directory is mounted at `/imges` with no auth and no limit,
  so charging for it protects nothing while making the inventory **card view** (30 images per
  batch) look like abuse. Anything that adds a public endpoint doing real work must call
  `check_public_rate_limit(request)` itself, at the point where the work begins.
- `MAINTENANCE_AUTO`: Set to `0` to disable the cleanup pass (`maintenance.py`). It runs at startup
  and then every `MAINTENANCE_INTERVAL_HOURS` (default 6; `0` = startup only) — the public thumbnail /
  Mercari image proxy can be made to write cache files without auth, so startup-only lets the disk fill.
  Nothing else in this codebase reclaims anything, so without it `system_logs` (~270 rows/day),
  terminal `task_queue` rows, `detail_json` on soft-deleted todos, and the `_thumbs` /
  `_mercari_cache` image directories grow without bound. Retention/caps:
  `MAINTENANCE_SYSTEM_LOG_DAYS` (90) / `MAINTENANCE_TASK_QUEUE_DAYS` (30) /
  `MAINTENANCE_TODO_DETAIL_DAYS` (30) / `MAINTENANCE_THUMBS_MAX_MB` (512) /
  `MAINTENANCE_CDN_CACHE_MAX_MB` (256). Set any to `0` to skip that item. It runs once per boot in
  a thread (deleting files is blocking IO and must not delay `mark_ready`), never touches
  pending/running task rows, and swallows every error — cleanup must never block startup.
- `TEST_DATABASE_NAMES`: Extra comma-separated MySQL names to treat as test DBs. See Database Safety.
- `DB_DESTRUCTIVE_SCHEMA_SYNC`: Set to `0` to skip the drop-unknown-tables / drop-undeclared-columns
  startup passes (by default they run on every database, production included). See Database Safety.
- `PURCHASE_DETAIL_AUTO` (默认开) / `PURCHASE_DETAIL_MAX_PER_RUN` (20) /
  `PURCHASE_DETAIL_MAX_FAILURES` (3) / `PURCHASE_DETAIL_TIMEOUT_SEC` (90): 购入商品同步后
  在**同一浏览器会话**里逐笔抓取取引详情的开关与限流。每笔都是一次完整页面加载，首次导入
  几十笔就是几十次——`MAX_PER_RUN` 限一轮的量，剩下的下轮再来。见 購入した商品 above。
- `TXDETAIL_PRECACHE_MAX_PER_RUN`: How many transaction details the post-sync precache may fetch in one
  run (default 20). Each one is a full browser page load holding the account's serial queue, so an
  unbounded backlog would block it for minutes; the rest carries over to the next tick. A todo that
  fails `PRECACHE_MAX_FAILURES` (3) times in a row leaves the candidate set entirely — without that,
  a permanently unfetchable todo is retried on *every* tick forever. Manual 刷新抓取 still works, and
  a successful fetch resets the counter.
- `DELIVERY_GEO_AUTO` (默认开) / `DELIVERY_GEO_MAX_PER_RUN` (50，每条任务的件数) / `DELIVERY_GEO_ITEM_DELAY_SEC` (1.5) /
  `DELIVERY_GEO_INTERVAL_SEC` (600) / `DELIVERY_GEO_INITIAL_DELAY_SEC` (120): 已完成订单派送目的地回填（见 delivery_destinations）。
- `MERCARI_QR_INJECT_RESULT`: Set to `0` to skip the `BarcodeDetector` result-injection layer on
  メルカリ's QR scanner page and go straight to pushing the re-encoded code. Kill switch for a hook
  into a third-party page that cannot be tested from here. See Task Queue above.
- `BULK_SHIPPING_DURATION_ITEM_DELAY_MIN_SEC` / `..._MAX_SEC` (default 30 / 90): random wait between
  two items **of the same account** in the 一键修改发货时效 batch; different accounts run in parallel
  and are not paced against each other. See 一键修改发货时效 above.
- `WEB_DRIVE_QUEUE_IDLE_CLOSE_SEC` / `WEB_DRIVE_PROFILE_RELEASE_DELAY_SEC` / `WEB_DRIVE_PROFILES_DIR` / `WEB_DRIVE_LAUNCH_RETRY_DELAYS_SEC` / `MERCARI_BROWSER_TASK_TIMEOUT_SEC`: Playwright session lifetime, profile storage and retry tuning.
- `WEB_DRIVE_FORCE_HEADED_DEBUG`: Force **every** automation browser headed. Fallback only — the
  switch lives in the `[config]` table (`web_drive_force_headed_debug`, System 配置 → 自动化浏览器,
  feature `system/config:service`) and wins when set; with neither, the default is **on** (headed).
  Toggling takes effect for the next browser launch, no restart (already-open sessions keep their mode).
- `SSL_MITM_LISTEN_PORT` / `SSL_MITM_AUTO_TRUST_WINDOWS` / `MERCARI_SSL_MITM_DIR`: mitmproxy port, cert trust and working directory.
- `MERCARI_WEBSIDE_DIST` / `MERCARI_NO_STATIC`: Override or disable SPA static hosting.

**Frontend** (`webside/.env.development`):
- `MERCARI_DEV_PUBLIC_ORIGIN`: Set when nginx serves the dev server over https (e.g. `https://host`).
  **Only its scheme and port are read** — the hostname matches nothing. `wss` + that port are derived
  from it; without it an https page's `ws://` HMR socket is blocked as mixed content.
- `MERCARI_DEV_HMR_CLIENT_PORT`: Manual override for the HMR client port

## Accessing the Application

**Development**:
- Frontend: http://localhost:9600
- Backend API: http://localhost:9601
- OpenAPI docs: **disabled by default** — `/docs`, `/redoc` and `/openapi.json` return 404 unless
  `MERCARI_ENABLE_DOCS=1` (they would otherwise expose every route to an unauthenticated LAN).
- Health check: http://localhost:9601/mercariV2/health (legacy alias: `/api/health`).
  Both return **503 while starting up** and only `200 ok` once `mark_ready()` fires.

**Ports differ between dev and packaged builds**: uvicorn listens on **9601 in development** but
defaults to **9600 when frozen** (the .exe serves the API and the built SPA together, and there is
no Vite to collide with). Override with `MERCARI_PORT` / `MERCARI_HOST`.

**Network Access**: Vite and uvicorn are both bound to `0.0.0.0` — LAN access via `https://<your-ip>:9600`.

## 列表页的筛选栏与统计条（`webside/src/styles/page-modules.css`）

全站列表页的筛选栏（`search-card → search-row → search-left-group + search-actions`）、
统计条（`stats-card → stat-grid → stat-card`）与带条数的筛选 chip（`search-filter-chip`）
只有这一份样式，结构写在该文件头部注释里。新页面照抄结构即可，**不要在页内 style.css 重写
这些类**：scoped 规则特异性更高，页内留一份就会把共用样式整段顶掉，各页又会慢慢漂开。
也不要再用 `el-row`/`el-col` 排筛选栏——`:md="16"` 把两块写死成百分比，控件多了挤在左边。
控件的最小宽度（普通 150px、关键词 180px、日期区间 240px）与手机端两两一行也都在这里。
例外：仪表盘的 KPI 卡（带环比与迷你图）与仓库页卡片头的汇总是各自的版式，没有并进来。

## Adding a New API Route

1. Create `backend/src/use_web/<page>/API.py` exposing `router`, with handlers in
   `backend/src/use_web/<page>/units/*.py` (keep `API.py` to routing + request models)
2. Register it in `backend/src/use_web/API.py` with
   `router.include_router(x_router, prefix="/<page>", tags=["<page>"], dependencies=_AUTH)`.
   Omit `dependencies=_AUTH` **only** for a deliberately public `public_router`.
3. Do **not** touch `main.py` — it only mounts the `/mercariV2` root router.
4. Frontend: add `webside/src/api/<page>.js`, re-export it from `api/index.js`, add the route in
   `webside/src/router/index.js`, and add strings to **all three** `i18n/locales/` files.
5. If it is a new menu page: add it to `webside/src/constants/menu.js` **and**
   `backend/src/page_access.py::PAGE_KEYS`, and guard its router with `require_page(...)`
   (see 系统角色 / 页面权限).

## Adding a New Database Table

1. Create model in `backend/src/db_manage/models/mymodel.py` extending `BaseModel`
2. Define `get_table_name()`, `get_fields()`, optionally `get_indexes()`
3. Import & register in `backend/src/db_manage/db_manager.py`
4. Table auto-created on backend startup via `init_database()`

## Useful Commands

| Task | Command |
|------|---------|
| Backend dev (auto-reload) | `cd backend && python -m uvicorn main:app --reload --host 0.0.0.0 --port 9601` |
| Frontend dev | `cd webside && npm run dev` |
| Frontend build | `cd webside && npm run build` |
| Backend deps | `cd backend && pip install -r requirements.txt` |
| Frontend deps | `cd webside && npm install` |
| Disable heavy startup features | `SSL_MITM_AUTO_START=0 MERCARI_PROXY_AUTO_START=0 IMAGE_SEARCH_AUTO_INDEX=0 MERCARI_AUTO_FETCH=0 python -m uvicorn main:app --reload --host 0.0.0.0 --port 9601` |
| Syntax-check backend edits | `cd backend && python -m compileall -q src main.py` |
| Find over-length files | `find backend/src -name "*.py" -exec wc -l {} + \| sort -rn \| awk '$1>500'` |
| SQLite → MySQL migration | `cd backend && python -m tools.sqlite_to_mysql` |
| Package Windows .exe | `pyinstaller.bat` (edit `VERSION` / `BUNDLE_OCR` at the top first) |

**There is no test suite, linter, or formatter in this repo** — no pytest/ruff/eslint config, and
`npm` exposes only `dev` / `build` / `preview`. Do not invent a `npm test` or `pytest` command.
Verify backend changes with `python -m compileall` (already allow-listed in `.claude/settings.json`)
and frontend changes with `npm run build`; behavioral changes must be exercised against a running
instance. The two `backend/tools/test_*.py` files are standalone scripts, not a test framework.
`start.bat` assumes a conda env named `mercari` and runs `python main.py` (not uvicorn directly).
---

# Working Style

Behavioral guidelines to reduce common LLM coding mistakes.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
