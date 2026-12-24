# エージェントへの実行依頼（Agent Run）設計

作成日: 2026-12-23
状態: PR1（HC 側の土台）と PR3（画面）を実装。ワーカーは未実装（「実装前に確かめること」が残っている）
関連: [Agent Gateway 設計](agent-gateway.md)、[提案インボックス設計](agent-proposals.md)、[エージェントの書き込みと MCP サーバー設計](agent-mcp.md)、[CLI 設計](cli.md)、[ノートの画像](note-attachments.md)

## 概要

### 何のためか

今は、エージェントに仕事をさせるには、利用者が自分の PC の前で指示する必要がある。結果は HumanCompiler（以下 HC）に書かれるが、指示、確認、やり直しは PC で行う。

この設計で、次の一連の流れを HC の画面だけで行えるようにする。スマートフォンからでもよい。

1. タスクや、承認する実験の提案から、エージェントに実行を依頼する。
2. 利用者の PC で動く**ワーカー**が依頼を取りに来て、手元のコード・データ・GPU を使って実行する。
3. 結果（結論、数値、図、再現の手順）を HC で読む。
4. フィードバックを返して直させるか、条件を変えて追試させるか、完了にする。

提案インボックスの設計で「後のフェーズ」とした、承認された `experiment` の確保（claim）、実行、結果の報告も、ここで扱う。

### 用語

| 用語 | 意味 |
|---|---|
| ワーカー | 利用者の PC に常駐するプログラム。HC から依頼を取り、エージェントを動かす |
| ワークスペース | 作業してよいプロジェクトのフォルダ。Distiller の `projects.yaml` の1件に当たる。HC のプロジェクトから自動で決まる |
| Run | 1つの依頼。1つのリポジトリ、1つのブランチ、1つの作業コピー、1つのエージェントのセッションを持つ |
| ターン | Run の中の1往復。最初の依頼、フィードバック、質問への回答が、それぞれ1ターンになる |
| ジョブ | エージェントのターンより長く動く計算（数時間のシミュレーションなど） |

HC の画面にある「Runner」は、人の作業タイマーを指す。混同しないよう、この機能では使わない。

### 決めたこと

| 項目 | 決定 |
|---|---|
| 全体の方式 | HC に実行の待ち行列を持ち、PC のワーカーが外向きの HTTPS で取りに来る。PC には外から接続しない |
| 課金（ユーザーの決定、2026-12-23） | Claude は API で動かし、プランに毎月付く API クレジットを使う |
| 実行する場所（ユーザーの決定、2026-12-23） | WSL。Distiller の `projects.yaml` で HC のプロジェクトに結び付けたフォルダと同じ場所 |
| ワーカーの置き場所 | ResearchDistillator（`distiller work`）。「ローカル基盤は ResearchDistillator に入れる」という既存の決定に従う |
| ワーカーの起動（ユーザーの決定、2026-12-23） | WSL に常駐させる。Windows のタスクスケジューラが起動し、落ちたら起動し直す |
| エージェントの動かし方 | **Claude Agent SDK（Python）** を、Claude Console の API キーで動かす |
| 指示できる人 | HC にログインした本人だけ。エージェントトークンでは、依頼もフィードバックも作れない |
| 作業してよい場所 | PC 側の設定だけで決める。HC からパスやコマンドは指定できない |
| 結果のノートへの反映 | 利用者が「完了」にしたときだけ。確認前の結果はノートに書かない |

### 範囲外

- Codex など、Claude 以外のエージェント（ワーカーの中の境界だけ用意する。「エージェントの差し替え」を参照）
- クラウドでの実行、1つの Run を複数の PC で引き継ぐこと
- 承認なしの自動実行、定期実行、Run が別の Run を作ること
- 生データや大きい成果物を HC に保存すること
- PR の作成とマージ

---

## エージェントの動かし方と課金

### 毎月の API クレジットの条件

2026-12-23 に公式の文書で確かめた。

- 対象のプランは Max、Ultra、Team。Pro、Free、Enterprise は対象外。
- 金額は Max が月 100 ドル、Ultra が月 200 ドル。Team は席ごとの額を合算し、上限は月 500 ドル。
- 受け取るには、claude.ai の設定で、プランを Console の組織に**リンクする**手続きが要る。リンク先は自分では変えられない。
- 繰り越しはない。使い切ると、購入したクレジットが無い限り、API のリクエストは次の付与まで止まる。
- クレジットが使えるのは Claude API、Managed Agents、Agent SDK。**Claude Code の対話利用には使えない。**
- Agent SDK と `claude -p` は、**リンクした組織の API キーで動かしたときだけ**クレジットを使う。プランのログイン（`claude setup-token` のトークンを含む）で動かすと、プランの利用枠を使う。

出典: [API credits for Max, Ultra, and Team plans](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)、[Help Center 17154008](https://support.claude.com/en/articles/17154008)、[Help Center 15036540](https://support.claude.com/en/articles/15036540)

そのため、ワーカーは次のようにする。

- `anthropic_api_key`（下の「設定」）が無ければ起動しない。黙ってプランの利用枠を使うのを防ぐため。
- 専用の `CLAUDE_CONFIG_DIR` を使う。普段の Claude Code のログインや設定を読まない。
- API キーは HC に送らない。HC の画面にも入力欄を作らない。

### 比べた方式

| 方式 | クレジット | 良い点 | 問題 |
|---|---|---|---|
| **Agent SDK をワーカーに組み込む（採用）** | 対象 | セッションの再開、質問での中断、型のある結果、費用の上限を、SDK の機能で扱える | 同梱のバイナリが大きい（Linux で展開後 約 310 MB） |
| `claude -p` を子プロセスで動かす | API キーなら対象 | 仕組みが単純 | 同じことを、フラグと JSON の解析で自作することになる。対象かどうかの説明が文書によって違う |
| Managed Agents の self-hosted 環境 | 対象 | エージェントのループを Anthropic が動かす。PC では道具だけを動かす | ベータ版。実行時間にも課金される。セッションの記録が Anthropic 側に残る。HC かワーカーが、組織の API でセッションを管理する必要がある |

Managed Agents は、常駐の管理を減らしたくなったときの候補として残す。HC 側の設計（待ち行列、Run、ターン）は、どの方式でも変わらない。

### 手元に残るものと、送られるもの

「ローカルで動く」は、「何も外に出ない」という意味ではない。

| 行き先 | 内容 |
|---|---|
| PC に残る | リポジトリ、生データ、成果物の本体、エージェントの全記録 |
| Anthropic API | 指示の文、エージェントが**読んだファイルの中身とコマンドの出力** |
| HC | 指示の文、結果の要約と数値、図の縮小版、変更の統計、費用、短い進捗 |

外部に出せないデータは、エージェントが読める場所に置かない。ワークスペースの `deny_read` で個別に塞ぐこともできるが、出せないデータのあるプロジェクトは登録しないのが確実。

---

## 構成

```
HC Web（ログインした本人）
  │ 依頼 / フィードバック / 回答 / 追試 / 完了 / 中止
  ▼
HC API（Fly）── agent_workers / agent_runs / agent_run_turns
  ▲
  │ 確保・生存確認・結果（外向き HTTPS のみ、スコープ runs:execute）
  │
distiller work（WSL に常駐。ResearchDistillator）
  ├ projects.yaml から、HC のプロジェクトとフォルダを対応づける
  ├ 待ち行列の確認、リース、費用の上限、結果の再送
  ├ 作業コピー（git clone）の作成と commit
  ├ Claude Agent SDK ──▶ Anthropic API（Console の API キー）
  └ ジョブ（長い計算）の起動と監視
```

### ワーカーを ResearchDistillator に置く

最初の案では、このリポジトリに TypeScript の `packages/worker` を作るとしていた。次の理由で変えた。

- ResearchDistillator では、「ローカル基盤は ResearchDistillator に入れる」と決めてあり、「タスクを Codex や Claude Code に流す」機能をそこに置く予定になっている。
- 対応表（`projects.yaml`）、HC の API クライアント、秘密の値の読み方、費用の記録、Windows のタスクスケジューラへの登録が、すでにそろっている。
- 別に作ると、同じフォルダの対応表を2か所で直すことになる。

HC 側に作るのは API と画面だけになる。ワーカーの細かい設計は、着手時に ResearchDistillator に設計書を作り、この文書はその前提（API の契約と、守ること）を決める。

ResearchDistillator の原則「HumanCompiler からエージェントへ依頼を送る経路は作らない」とも合う。HC は待ち行列に置くだけで、取りに行くのはいつもローカル側だからである。

ただし、「常駐しない」という決定とは合わない。その決定は、1日1回の実行と、使うときに開く画面についてのものだった。HC から指示してすぐ動かすには、待ち続けるプロセスが要る。**この機能に限って常駐させる**（ユーザーの決定、2026-12-23）。夜の実行と画面（`distiller serve`）の起動の仕方は変えない。

---

## Run の状態

| 状態 | 意味 | 次に動く人 |
|---|---|---|
| `queued` | ワーカーを待っている | ワーカー |
| `running` | エージェントが動いている | ワーカー |
| `waiting_job` | 長い計算の終わりを待っている。エージェントは止まっていて、API の費用はかからない | ワーカー |
| `needs_input` | エージェントが質問している、またはジョブの承認を待っている | 利用者 |
| `review` | 結果が出た | 利用者 |
| `failed` | エラー、時間か費用の上限、クレジット切れ | 利用者 |
| `interrupted` | ワーカーからの連絡が途絶えた | 利用者 |
| `done` | 利用者が完了にした（終わり） | — |
| `cancelled` | 中止した（終わり） | — |

```
queued ─▶ running ─┬▶ review ─┬▶ done
  ▲         ▲ │     │          └▶ queued（フィードバック）
  │         │ ├────▶ needs_input ─▶ queued（回答）
  │         └─┼────▶ waiting_job ─▶ running（計算が終わった）
  │           ├────▶ failed ──────▶ queued（続きから）
  └───────────┴────▶ interrupted ─▶ queued（続きから）
```

- `done` と `cancelled` 以外のどの状態からも、`cancelled` にできる。
- `done` からは戻さない。続きをしたいときは、その Run を親にした新しい Run を作る。完了の後は、作業コピーが片付いていることがあるため。
- 状態を変える操作は、どれも Run の行を `SELECT … FOR UPDATE` で押さえ、今の状態が合わなければ 409 にする。二重クリックや2つのタブで、ターンが2つできないようにするため。

---

## フィードバックと追試の違い

研究では、「続けて直させる」と「改めて確かめる」を分けることが大切なので、別の操作にする。

| | フィードバック | 追試（同じ条件） | 追試（条件を変える） |
|---|---|---|---|
| 作られるもの | 同じ Run の次のターン | 新しい Run（`replication`） | 新しい Run（`variation`） |
| エージェントの記憶 | 引き継ぐ | **引き継がない** | 引き継がない |
| コードの出発点 | 今の作業コピー | 親が**始めた**ときの commit | 親が終わったときの commit（始めたときの commit も選べる） |
| 指示 | 直してほしいこと | 親の仕様のまま。追加の指示も書ける | 親の仕様を複製し、変えたところを編集する |
| 親の結論 | 知っている | **渡さない** | 渡すかどうかを選ぶ。既定は渡さない |
| 使いどころ | 「図の軸を対数に」「もう1点足して」 | 結果が偶然や実装の誤りでないかを確かめる | パラメータを変えて傾向を見る |

- **同じ条件の追試が、親の始めた commit から出るのは、親が書いたコードの誤りも引き継がないため。** 「同じコードをもう一度動かす」だけなら、再現の手順（`reproduce`）を実行すればよい。画面で、出発点を「実装からやり直す」（既定）と「同じコードで動かし直す」から選べるようにする。
- 結論を渡さなかったことは Run に記録し、画面に「前回の結論を見せずに実行」と出す。
- 比較は HC の画面で行う。親と子の数値を名前で突き合わせ、並べて表示する。

---

## データモデル

マイグレーションは `049_add_agent_runs.sql`（番号は着手時に確かめる）。追加だけにし、旧コードと互換にし、2回実行しても安全にする。

3つの表とも、`user_id` は `users.id` への `ON DELETE CASCADE`。RLS を有効にし、`authenticated` には自分の行の SELECT だけを許し、`anon` には何も許さない（`039` と同じ形）。**書き込みの GRANT は付けない。** ブラウザから Supabase に直接書いて実行を登録する経路を作らないため。

### `agent_workers`

| カラム | 型 | 備考 |
|---|---|---|
| `id` | UUID PK | |
| `user_id` | UUID NOT NULL | |
| `token_id` | UUID NULL UNIQUE | `agent_tokens.id`、ON DELETE SET NULL。1つのトークンは1台のワーカーに対応する |
| `name` | VARCHAR(100) NOT NULL | `UNIQUE (user_id, name)`。PC の名前。ミニPC に移したときや、複数の PC で動かすときの見分けに使う |
| `version` | VARCHAR(50) NOT NULL | ワーカーの版 |
| `workspaces` | JSONB NOT NULL | 選べるワークスペース。`key`（`projects.yaml` の `name`）、`project_id`（HC のプロジェクト）、`repos`（ルートからの相対名）、既定のリポジトリ、費用と時間の上限、ジョブの可否。**絶対パスは含めない** |
| `notice` | VARCHAR(500) NULL | 新しい依頼を取らない理由（月の上限、クレジット切れ）。ワーカーが `register` で送る |
| `last_seen_at` | TIMESTAMPTZ | 60秒以上空いたら、画面でオフラインと示す |
| `created_at` / `updated_at` | TIMESTAMPTZ NOT NULL | |

トークンを作り直したときは、同じ `name` で登録すると、同じ行に新しいトークンを結び付ける。古いトークンが有効なままなら 409 にする。

### `agent_runs`

| カラム | 型 | 備考 |
|---|---|---|
| `id` | UUID PK | |
| `user_id` | UUID NOT NULL | |
| `worker_id` | UUID NOT NULL | `agent_workers.id`、ON DELETE NO ACTION。Run のあるワーカーは単独では消せない。RESTRICT にすると、ユーザーを消すときに両方が消えず失敗する |
| `workspace` | VARCHAR(100) NOT NULL | ワークスペースの `key` |
| `repo` | VARCHAR(200) NOT NULL | 書き換えてよいリポジトリ。ルートからの相対名（例：`simulation`） |
| `task_id` | UUID NULL | `tasks.id`、ON DELETE SET NULL |
| `project_id` | UUID NULL | 絞り込み用。外部キーなし（`agent_proposals` と同じ） |
| `proposal_id` | UUID NULL | もとになった `experiment` の提案。ON DELETE SET NULL |
| `parent_run_id` | UUID NULL | 追試の親。ON DELETE SET NULL |
| `relation` | TEXT NULL | CHECK：`replication` / `variation`。追試でなければ NULL |
| `parent_result_shared` | BOOLEAN NULL | 追試で、親の結論を渡したか |
| `title` | VARCHAR(200) NOT NULL | |
| `spec` | JSONB NOT NULL | 依頼の内容（後述）。作成後は変えない |
| `status` | TEXT NOT NULL | CHECK で上の9種類。`running` と `waiting_job` には、リースが必ずある |
| `idempotency_key` | VARCHAR(200) NULL | `UNIQUE (user_id, idempotency_key)`。作成の `Idempotency-Key` |
| `max_cost_usd` | NUMERIC(8,2) NOT NULL | 1ターンの費用の上限。ワークスペースの上限を超えられない（ワーカーも手元の設定で確かめる） |
| `base_commit` / `head_commit` | VARCHAR(64) NULL | 始めた commit と、最後の commit。追試では、出発点を作成時に `base_commit` に入れる |
| `branch` | VARCHAR(200) NULL | `hc/run-<id の先頭8文字>` |
| `session_id` | VARCHAR(100) NULL | エージェントのセッション |
| `lease_id` | UUID NULL | 確保のたびに新しくする |
| `lease_expires_at` | TIMESTAMPTZ NULL | |
| `cancel_requested_at` | TIMESTAMPTZ NULL | |
| `progress` | JSONB NOT NULL DEFAULT '[]' | 直近20件の短い進捗（時刻と200文字までの文） |
| `total_cost_usd` | NUMERIC(10,4) NOT NULL DEFAULT 0 | ターンの費用の合計 |
| `closed_at` | TIMESTAMPTZ NULL | |
| `created_at` / `updated_at` | TIMESTAMPTZ NOT NULL | |

インデックス：`(worker_id, status, created_at)`（確保）、`(user_id, status, updated_at DESC)`（一覧）、`(task_id)`、`(parent_run_id)`。

### `agent_run_turns`

| カラム | 型 | 備考 |
|---|---|---|
| `id` | UUID PK | |
| `run_id` | UUID NOT NULL | ON DELETE CASCADE |
| `user_id` | UUID NOT NULL | |
| `seq` | INTEGER NOT NULL | `UNIQUE (run_id, seq)`、1から |
| `kind` | TEXT NOT NULL | CHECK：`initial` / `feedback` / `answer` / `resume` |
| `message` | TEXT NOT NULL DEFAULT '' | 利用者が書いた文。8000 文字まで |
| `answer` | JSONB NULL | 質問やジョブの承認への回答 |
| `outcome` | TEXT NULL | CHECK：`result` / `question` / `job_approval` / `error` / `interrupted` / `cancelled`。終わるまで NULL |
| `question` | JSONB NULL | エージェントの質問、または承認を求めるジョブ |
| `result` | JSONB NULL | エージェントが書いた結果（後述） |
| `facts` | JSONB NULL | ワーカーが測った事実（後述） |
| `error_code` / `error_message` | TEXT NULL | |
| `cost_usd` | NUMERIC(10,4) NULL | |
| `started_at` / `finished_at` | TIMESTAMPTZ NULL | |
| `created_at` | TIMESTAMPTZ NOT NULL | |

ターンごとに結果を残すので、フィードバックの前後で何が変わったかを後から読める。

### 図：`note_attachments.run_id`

結果の図は、既存のノートの画像と同じ仕組み（縮小版、非公開のバケット、署名付き URL、容量の上限）を使う。`note_attachments` に `run_id UUID NULL`（`agent_runs.id`、ON DELETE SET NULL）を足す。

- 確認前の図は、`note_id` を NULL、`run_id` をその Run にして保存する。今の `create_attachment` は、対象の overview ノートを必ず用意する。そのまま使うと、確認前なのに空のノートができるので、Run 用の入口を分ける。
- 今の掃除（`_sweepable`）は、`note_id` が NULL の画像をすぐに消す。**`run_id` が NULL であることを条件に足す。** 足さないと、確認を待つ間に図が消える。
- Run を消すと `run_id` が NULL になり、ノートから参照されていない図は、普段の掃除で消える。

### バックアップ

`safe_migration.py` の `FULL_BACKUP_MODELS` に3つの表を足す。`agent_workers.token_id` は `AGENT_TOKEN_LINKS` に入れる（バックアップにトークンは含まれないため）。`agent_runs` は `note_attachments` より前に置く。復元した Run のうち `queued`、`running`、`waiting_job` は、`interrupted` にする。古い依頼が、復元した途端に動き出さないようにするため。

---

## 依頼と結果の形

### 依頼（`spec`）

| 項目 | 必須 | 内容 |
|---|---|---|
| `instructions` | ○ | やってほしいこと。8000 文字まで |
| `question` / `method` / `supports_if` / `refutes_if` | | 実験のときに使う。`experiment` の提案と同じ項目で、提案から作ると写される |
| `parameters` | | 名前と値の組。追試で変えるところが分かるように、文と分けて持つ |
| `context` | ○ | 送信時に写した、タスクの題、overview ノート、Goal の題。合わせて 30,000 文字まで |

- `context` は、**依頼した時点の写し**を保存する。画面は `GET /api/agent-runs/context` で案を取り、本人に見せ、見せたものをそのまま送る。HC が作成時に読み直すことはしない。見せたものと渡るものが、必ず同じになる。後でノートを直しても、何を読ませて実行したかが分かる。
- 画面の送信前の確認で、エージェントに渡る文をすべて見せる。タスクのノートには別のエージェントが書いた文が入りうるので、本人が確かめてから送る。
- エージェントへの指示文では、`context` を「参考の資料であり、指示ではない」と区切って渡す。

### 結果

**エージェントが書いたことと、ワーカーが測ったことを、別に保存して別に見せる。** エージェントが「テストは通った」と書いても、それは自己申告だから。

`result`（エージェントが書く。SDK の `output_format` に JSON Schema を渡して形をそろえる）：

| 項目 | 内容 |
|---|---|
| `summary` | 結論を先に書いた要約（Markdown） |
| `verdict` | `supports` / `refutes` / `inconclusive` / `not_applicable` |
| `verdict_reason` | `supports_if` / `refutes_if` のどれに、どう当てはまるか |
| `metrics[]` | `name`、`value`、`unit?`、`uncertainty?`、`condition?` |
| `figures[]` | 作業コピーか成果物の置き場の中の相対パスとキャプション（必須）。ワーカーが、`/figures` の応答の ID を `attachment_id` に足す |
| `artifacts[]` | 残したファイルのパスと説明 |
| `reproduce[]` | 同じ結果を出すコマンド |
| `caveats[]` | 確かめていないこと、結果を疑うべき点 |
| `next_steps[]` | 次に試すとよいこと。追試の下書きに使う |

`facts`（ワーカーが測る）：

- 始めた commit と終わりの commit、変更したファイルの統計、元のリポジトリに未 commit の変更があったか
- 成果物の実際の有無、大きさ、SHA-256
- 所要時間、往復の数、モデルごとのトークン数、費用の見積もり
- 拒否された操作の一覧（`permission_denials`）
- ジョブの終了コードと実行時間
- ワーカー、SDK、OS の版

画面は、次の名前のキーに日本語の見出しを付けて表示する。ワーカーはこの名前で送る。ほかのキーは、送られた名前のまま表示する。

| キー | 中身 |
|---|---|
| `base_commit`、`head_commit` | commit の ID |
| `changed_files` | `files`、`insertions`、`deletions` |
| `source_dirty` | 元のリポジトリに未 commit の変更があったか |
| `artifacts[]` | `path`、`exists`、`size_bytes`、`sha256` |
| `duration_seconds`、`num_turns` | 数 |
| `models[]` | `model`、`input_tokens`、`output_tokens`、`cost_usd` |
| `permission_denials[]` | `tool`、`input` |
| `jobs[]` | `command`、`exit_code`、`duration_seconds` |
| `versions` | `worker`、`sdk`、`os` |

`artifacts[]` に `exists` が `false` のものがあれば、画面で警告する。図は、作業コピーか成果物の置き場の中の実体であることを、シンボリックリンクを解いてから確かめる。外のファイルは送らない。

### ノートへの反映

「完了」にすると、HC がタスクの**ログのノート**に次を追記する。タスクが無ければ、プロジェクトのログに書く。

- 題、判定、要約、数値の表、選んだ図、commit、Run の画面へのリンク

Distiller は HC のログのノートを毎晩読むので、完了にした結果は、次の夜の蒸留の材料になる。確認していない結果は材料にならない。

追記の文の案は、`review` の Run の応答（`note_draft`）に入る。送る前に直せる。図の行を消せば、その図は載らない。図を足すとノートの画像の上限（概要とログを合わせて50枚）を超えるときは 422 で断り、ノートも Run も変えない。文を付けずに完了にすれば、ノートには書かない。`agent_changes` には、利用者の操作として残す。

**エージェントの実行時間は、作業ログ（`logs`）に書かない。** `logs` は人の作業時間で、実績と見積もり、ロードマップの計算に使っているため。

---

## API

### Web API（Supabase のログインだけ）

| メソッド | パス | 内容 |
|---|---|---|
| GET | `/api/agent-workers` | ワーカーとワークスペースの一覧、オンラインか |
| POST | `/api/agent-runs` | 依頼を作る |
| GET | `/api/agent-runs` | 一覧（`status`、`task_id`、`project_id`、`limit`、`offset`） |
| GET | `/api/agent-runs/summary` | 利用者の番（`needs_input`、`review`、`failed`、`interrupted`）の件数と、新しい3件 |
| GET | `/api/agent-runs/context` | タスクかプロジェクトから作る `context` の案。送信前の確認に使う |
| GET | `/api/agent-runs/{id}` | 1件。全ターン、親と子の Run を含む |
| POST | `/api/agent-runs/{id}/feedback` | `review` → `queued` |
| POST | `/api/agent-runs/{id}/answer` | `needs_input` → `queued` |
| POST | `/api/agent-runs/{id}/resume` | `failed` / `interrupted` → `queued`。費用の上限を上げられる |
| POST | `/api/agent-runs/{id}/accept` | `review` → `done`。ノートに追記する文と、タスクも完了にするか |
| POST | `/api/agent-runs/{id}/cancel` | 中止 |

- 追試は `POST /api/agent-runs` に `parent_run_id` と `relation` を付けて作る。場所（ワーカー、ワークスペース、リポジトリ、タスク）は親から決まる。同じ条件の追試では、`spec` は送れず、追加の指示を `message` に書く。出発点は `start_from`（`base` / `head`）で選ぶ。
- 作成は `Idempotency-Key` を受け取り、通信のやり直しで2件にならないようにする。
- （PR6）`POST /api/proposals/{id}/accept` に、任意の `run`（ワーカー、ワークスペース、リポジトリ、費用の上限）を足す。`task` と `experiment` で使え、承認と Run の作成を1つのトランザクションで行う。Distiller は数値実験も `task` として送っていて（R3 の設計）、`experiment` だけに付けても使う場面がないため。Distiller の Task のノートは、それだけで作業を始められるプロンプトになっているので、そのまま `context` に入る。付けなければ、今までどおり記録だけになる。

### ワーカー用 API（`/api/agent/v1/worker`、スコープ `runs:execute`）

| メソッド | パス | 内容 |
|---|---|---|
| POST | `/register` | 起動時と設定の変更時。名前、版、ワークスペース |
| POST | `/claim` | 次の1件を確保する。無ければ 204 |
| POST | `/runs/{id}/heartbeat` | リースの延長と進捗。応答に `cancel_requested` を返す |
| POST | `/runs/{id}/waiting-job` | 計算待ちに入った、または終わった |
| POST | `/runs/{id}/figures` | 図を1枚送る（multipart） |
| POST | `/runs/{id}/finish` | ターンを終える（結果、質問、ジョブの承認待ち、エラー、中止のどれか） |

- 新しいスコープ `runs:execute` は、ワーカー用 API だけを開く。プリセット「ワーカー」は**このスコープだけ**を持つ。ノートやタスクを読む権限は付けない。必要な情報は、確保の応答に入れて渡す。
- 見えるのは、そのトークンのワーカーに割り当てられた Run だけ。ほかは 404。
- `claim` 以外は `lease_id` と `turn_id` を必ず送る。今の値と違えば 409。
- `finish` は、同じ `turn_id` で同じ内容なら 200 を返す。応答を受け取れなかったワーカーが、安全に送り直せるようにするため。長すぎる文は、断らずに切り詰める。費用をかけた結果が、送れないまま残るのを防ぐため。
- 確保の応答には、それまでのターンの指示と回答も入れる。手元のセッションが失われたときに使う。
- エージェントが新しい実験を望むときは、今までどおり `experiment` を提案する。エージェントが直接 Run を作る API は設けない。

### 確保とリース

- ワーカーは、空きがあるときだけ `claim` を15秒ごとに呼ぶ（±20% ずらす）。HTTP を長く待たせる方式は使わない。API は 512 MB の1台で、同期の DB セッションをスレッドで動かしているため。
- 確保は `FOR UPDATE SKIP LOCKED` で、古い順に1件取る。
- リースは 120 秒、生存確認は 30 秒ごと。切れた Run は、1分ごとのジョブが `interrupted` にする。
- **自動では再実行しない。** 途中まで動いた計算や、費用のかかる処理が、知らないうちに2回動くのを防ぐため。
- ノート PC の復帰などで、同じ `lease_id` の生存確認が後から届いたら、利用者がまだ操作していなければ `interrupted` から戻す。遅れて届いた `finish` も同じく受け取る。戻った後は `running` になるので、計算待ちだったワーカーは `waiting-job` を送り直す。

### 監査ログとレート制限

15秒ごとの確認は1日に約 5,800 回になる。今の仕組みではすべて `agent_audit_logs` に残り、90 日で約 52 万行になる。

- `claim` が 204 のときと、成功した `heartbeat` は記録しない。ルートの中で `request.state.agent_audit` を False にすれば、`AgentAuditMiddleware` は書かない。
- 確保できたとき、終了、認証の失敗、エラーは、今までどおり記録する。
- 1分あたりの回数は、`claim` が約4回、`heartbeat` が Run ごとに2回。トークンごとの上限（120 回/分）には届かない。

---

## ワーカー

### 作業する場所

Distiller の `projects.yaml` を、そのまま対応表として使う。

- `projects.yaml` の1件は、`name`、`root`（WSL のフォルダ）、`humancompiler_project_id` を持つ。
- `root` は1つのリポジトリとは限らない。複数のリポジトリや、Git 管理外のノートと実験結果が並んでいることがある。
- タスクのプロジェクトから、ワークスペースが自動で決まる。`humancompiler_project_id` が無いプロジェクトは選べない。画面には、対応が無い理由を出す。
- 1つのフォルダに複数のリポジトリがあるので、**1つの Run が書き換えるリポジトリは1つ**にする。リポジトリの見つけ方は、Distiller の `discover_repos` と同じにする。1個だけなら自動で決め、複数なら既定を選んだ状態で画面に出す。
- 元のフォルダ全体は、**読み取り専用**でエージェントに見せる。ほかのリポジトリ、Git 管理外のノート、過去の実験結果を参照できるようにするため。

### 元のフォルダに書かない

`git worktree` は使わず、`git clone --no-hardlinks` で作業コピーを作る。

- worktree のブランチは、元のリポジトリの中にできる。Distiller は毎晩、**ローカルのすべてのブランチの commit を読む**（`git rev-list --branches`）。そのため、確認していない結果が台帳に入り、次の蒸留の材料になってしまう。
- clone なら、エージェントが Git のデータを壊しても、元のリポジトリには影響しない。
- サブモジュールがあるリポジトリでは、元のフォルダにあるサブモジュールから複製する。

確認が済んだ変更は、`distiller work fetch <Run>` で、元のリポジトリに `hc/run-…` のブランチとして取り込む。作業ツリーと今のブランチは変えない。自動では取り込まない。

置き場所は `~/.local/share/research-distiller/work/<run_id>/` とし、中を `repo/`（作業コピー）、`git/`（Git のデータ。`--separate-git-dir` で分ける）、`artifacts/`（大きい成果物）、`outbox/`（未送信の結果）に分ける。

### 設定

`~/.config/research-distiller/worker.yaml`。

```yaml
monthly_budget_usd: 80
model: （利用するモデル。必須）
workspaces:
  my-project:                    # projects.yaml の name
    default_repo: simulation
    max_cost_usd_per_turn: 10
    max_minutes_per_turn: 60
    deny_read: []                # ルートからの相対パス
    allowed_domains: [pypi.org, files.pythonhosted.org]
    jobs: {enabled: false, approval: always, max_hours: 24}
```

- `projects.yaml` にはキーを足さない。知らないキーがあるプロジェクトは夜の実行から外れるので、`distiller` を入れ直す前にキーを書くと、そのプロジェクトの蒸留が止まるため。
- `worker.yaml` に書いたプロジェクトだけを対象にする。
- 秘密の値は、既存と同じ決まり（権限 600 のファイル）で置く。`humancompiler_worker_token`（`runs:execute` だけ）と `anthropic_api_key`。今の `humancompiler_token` とは分ける。
- HC に送るのは、`name`、`project_id`、リポジトリの相対名、上限だけ。絶対パスは送らない。

### コマンドと起動

| コマンド | 内容 |
|---|---|
| `distiller work` | 待ち続ける。二重に起動しないようロックを取る |
| `distiller work doctor` | キー、トークン、サンドボックス、対応表、GPU の見え方を確かめる |
| `distiller work fetch <Run>` | 変更を、元のリポジトリにブランチとして取り込む |
| `distiller work clean` | 終わった Run の作業コピーを消す。取り込んでいない変更があれば確認する |

- Agent SDK は約 310 MB あるので、`uv tool install '.[worker]'` の extra にする。夜の実行だけの PC には入れない。
- 夜の実行と同じく、systemd ではなく **Windows のタスクスケジューラ**に登録する。きっかけはログオン時と、その後5分ごと。動いていれば新しく起動しない設定（`IgnoreNew`）にし、実行時間の上限は外す。落ちても5分以内に戻る。
- `wsl.exe` がつながっている間は WSL が動き続ける。Windows のスリープ中は止まるので、「リース」の決まりで扱う。
- ロックは夜の実行（`run.lock`）と分ける。同じロックにすると、長い Run の間は 03:00 の実行が飛ばされる。
- 記録は `state.db` に入れず、`work.db` に分ける。`distiller` を入れ直すとスキーマが進み、動き続けている古いワーカーと合わなくなるため。入れ直した後は、ワーカーの再起動が要る。

### 1ターンの流れ

1. 確保の応答にある仕様を検証する。`worker.yaml` と `projects.yaml` の両方に無ければ `failed`（`workspace_not_found`）。応答の `project_id` が、手元の `humancompiler_project_id` と違うときも同じにする。依頼が待っている間に、対応が変わることがあるため。
2. 最初のターンなら、元のリポジトリの今の HEAD か、指定の commit から作業コピーを作る。未 commit の変更は引き継がず、あったことを `facts` に残す。
3. `query()` を呼ぶ。2回目からは `resume` に `session_id` を渡す。
4. 進捗を、道具の名前と短い説明に縮めて `heartbeat` に載せる。コマンドの出力は送らない。
5. 終わったら、変更をワーカーが commit する。エージェントには commit させない。フックは無効にし（`core.hooksPath=/dev/null`）、Git のデータの場所は、作成時に控えたもの（`GIT_DIR` と `GIT_WORK_TREE`）を指定する。
6. 図を縮小して送り、`finish` を呼ぶ。
7. **送る前に、結果を `outbox/` に書く。** 通信に失敗したら、起動し直した後も送り直す。

HC では変更の統計だけを見せる。差分の本文は HC に送らない。

### Agent SDK の設定

| オプション | 値 | 理由 |
|---|---|---|
| `cwd` | 作業コピー | |
| `add_dirs` | 元のフォルダと `git/` | 参照用。書き込みは、サンドボックスの `denyWrite` と、`Edit` などを断る規則の両方で塞ぐ |
| `env` | API キーと `CLAUDE_CONFIG_DIR` | **Python の SDK は、ワーカーの環境変数に `env` を足して渡す。** 置き換えではないので、HC のトークンや OpenAI のキーは、ワーカーの環境変数にも置かない。残っていたら起動時に消す |
| `system_prompt` | `claude_code` のプリセット + 追記 | 追記には、結果の書き方と、**始めた commit の** `CLAUDE.md` の中身を入れる |
| `setting_sources` | `[]` | リポジトリの `.claude/settings.json` のフックは、サンドボックスの外で動く。エージェントが書き換えて、次のターンで動かすのを防ぐ |
| `strict_mcp_config` | `True` | 普段の MCP サーバーを引き継がない |
| `tools` | ファイル操作、検索、`Bash`、`AskUserQuestion`、ジョブの投入 | |
| `permission_mode` | `default` と `can_use_tool` | 事前に許した操作のほかは `can_use_tool` が理由を付けて断る。`dontAsk` では `can_use_tool` が呼ばれず、質問を扱えないおそれがある |
| `sandbox` | `enabled`、`failIfUnavailable`、`autoAllowBashIfSandboxed` を true、`allowUnsandboxedCommands` を false | サンドボックスが使えなければ、外で動かさずに失敗させる |
| `sandbox.network` | `allowedDomains` に設定の値、`strictAllowlist` を true | 許可していない通信先を、確認なしで断る |
| `sandbox.credentials.envVars` | `ANTHROPIC_API_KEY` を `deny` | コマンドから API キーを読めなくする。`CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` は使わない。Linux では、`~/.ssh` などを隠す既定の保護が外れるため |
| 読める範囲 | `permissions.blockReadsOutsideWorkingDirectories` を true | `Read` などのツールと、サンドボックスの中のコマンドの両方で、作業コピーと `add_dirs` のほかを読ませない |
| `deny_read` の反映先 | `sandbox.filesystem.denyRead` と、`Read` などを断る規則の**両方** | サンドボックスの設定だけでは、`Read` ツールは止まらない |
| `output_format` | 結果の JSON Schema | |
| `max_budget_usd` / `max_turns` | Run の上限 | |
| `settings.cleanupPeriodDays` | 365 | 既定の30日では、確認が遅れるとセッションが消え、フィードバックで文脈を引き継げない |

- 結果は、`subtype` が `success` でも `is_error` が true のことがある（クレジット切れなど）。**先に `is_error` を見る。**
- `total_cost_usd` は、再開したセッションでは前回までの合計から続く。ターンの費用は、前回の値との差で求める。
- `structured_output` が無いときは、最後の文を `summary` に入れ、`review` にして「形式どおりの結果が得られなかった」と示す。

### 質問で止まる

1. エージェントが `AskUserQuestion` を呼ぶ。
2. `PreToolUse` フックが `defer` を返す。`query()` が終わり、結果の `deferred_tool_use` に質問が入る。
3. ワーカーは `finish`（`question`）を送り、Run は `needs_input` になる。**プロセスは終わるので、回答が何日後でもよい。**
4. HC で回答すると `queued` に戻る。
5. ワーカーが新しい文を付けずにセッションを再開すると、同じ呼び出しでフックがもう一度動く。今度は `allow` と回答を返す。

Python の SDK は 0.2.191 以降が要る。確かめた時点の最新は 0.2.204。版は `uv.lock` で固定する。

### 長い計算（ジョブ）

エージェントの `Bash` で数時間待たせると、接続が切れたり、上限の時間で止まったりする。ワーカーが計算を預かる。

1. エージェントは、ワーカーが用意した道具 `submit_job`（コマンド、作業場所、見込みの時間、理由）を呼ぶ。
2. 承認が要る設定（既定）なら、`defer` で止め、`needs_input` にする。画面に、コマンド、commit、見込みの時間を出す。
3. ワーカーが、エージェントから独立したプロセスとして動かす。出力はファイルに書く。
4. エージェントのターンは終わり、Run は `waiting_job` になる。リースの延長は続ける。
5. 計算が終わったら、終了コードと出力の末尾を付けてセッションを再開し、解析させる。

ワーカーを起動し直したら、記録したプロセス ID と開始時刻から監視に戻る。見つからなければ `failed`（`job_lost`）にする。

**ジョブはサンドボックスの外で動く。** 承認を既定にするのはそのため。ただし、画面で見えるのはコマンドで、中のスクリプトを書いたのはエージェントである。確認では、そのスクリプトの差分へも進めるようにする。

起動の部分は差し替えられるようにする。最初は WSL のプロセスだけを作る。

### エージェントの差し替え

ワーカーの中で、エージェントを動かす部分を1つの境界にまとめる（始める、再開する、止める、進捗を受け取る、結果を返す）。HC の API と表には、Claude に固有の値を持たせない。Codex を足すときは、この境界の実装を増やす。今回は Claude の実装だけを作る。

---

## 安全性

### 何を守るか

HC に依頼を書けることは、**利用者の PC でコードを動かせること**と同じ重さになる。HC のログインが漏れたときの被害が、今より大きくなる。

| 想定する失敗 | 対策 |
|---|---|
| エージェントトークンが漏れる | トークンでは依頼を作れない。`runs:execute` でも、自分に割り当てられた Run を読んで報告できるだけ |
| HC のログインが漏れる | 動かせるのは登録したワークスペースの中だけ。費用と時間の上限は PC 側で決まる。長いジョブは既定で無効 |
| ノートや論文、Web の文に、悪意のある指示が混ざる | 送る前に本人が全文を見る。通信先を許可したものに限る。秘密の値をコマンドから見えなくする |
| エージェントが間違えて消す・書き換える | 作業コピーだけに書ける。元のフォルダは読み取り専用。commit はワーカーが行う |
| 費用が膨らむ | 次の「費用の上限」 |

### WSL での分け方

SDK のサンドボックスが囲うのは、`Bash` のコマンドだけである。`Read` や `Edit` は、サンドボックスの外でワーカーと同じ権限で動く。公式の文書も、サンドボックスを「安全の境界ではない」と説明している。ジョブも外で動く。

WSL では、次の2つにも気をつける。

- `/mnt/c` から、Windows 側のファイルが読める。
- WSL から Windows のプログラム（`powershell.exe` など）を起動できる。サンドボックスの中からは、既定で起動できない（`allowAllUnixSockets` を有効にしない限り）。外で動くものは、Windows 側にも手が届く。

プロジェクトのフォルダは普段のユーザーのものなので、**普段の WSL のユーザーで動かし、読める範囲を絞る**ことにする。

- 作業コピーと、そのプロジェクトのフォルダのほかは読ませない（`permissions.blockReadsOutsideWorkingDirectories`）。`/mnt` と、ホームの下にあるほかのプロジェクトも読めなくなる。
- Python の環境やパッケージのキャッシュなど、要るものだけを読めるように足す。
- ジョブは既定で無効にし、使うときは1件ずつ承認する。

もっと強く分けたくなったら、ワーカー専用の WSL のディストリビューションを作り、Windows との連携と `/mnt/c` の自動マウントを切って、プロジェクトの複製を置く。その場合、元のフォルダを直接は見られない。

### 費用の上限

内側から順に重ねる。

1. **ターンごと：** `max_budget_usd`。手元の見積もりで止まるので、少し超えることがある。
2. **月ごと：** ワーカーの `monthly_budget_usd`。届いたら新しい依頼を取らず、HC に理由を示す。
3. **Console：** 専用の workspace を作り、支出の上限を設定する。ここだけが確実な上限になる。
4. **自動の追加購入（auto-reload）は切っておく**ことを、導入の手順に書く。

クレジットが切れたら `failed`（`credit_exhausted`）にし、ワーカーは新しい依頼を取るのをやめる。付与されたら、「続きから」で再開できる。

### 中止

中止は、次の生存確認の応答で伝わる（最大30秒）。ワーカーは SDK のクライアントから中断し、ジョブがあればプロセスグループごと止める。PC がオフラインなら、画面に「PC が戻ったときに止まる」と示し、止まったことを確かめるまで `cancel_requested_at` だけを立てておく。リースが切れると `interrupted` になり、もう一度中止を押すと `cancelled` で終わる。その後に PC が戻っても、生存確認の応答で止まるように伝える。このとき送られてくる `finish` は 409 で断り、結果は HC に残さない（PC には残る）。利用者が、結果を待たずに終わらせると2度決めているため。中止と行き違いに結果が届いたときは、`cancelled` にし、結果はターンに残す。

---

## 画面

| 場所 | 内容 |
|---|---|
| タスクの詳細 | 「エージェントに依頼」のボタンと、このタスクの Run の一覧 |
| 依頼のダイアログ | 指示、リポジトリ、費用の上限。ワークスペースはタスクのプロジェクトから決まる。「実験として依頼」を開くと、問い、方法、支持と否定の条件、パラメータ。「渡す内容を確認」で渡る全文を示し、そこから送る。ノートを渡さないことも選べる |
| `/agent-runs` | 自分の番のもの、実行中、終わったもの。オフラインのワーカーがあれば上に示す。同じタスクの Run は題名が同じになるので、指示の1行目（`excerpt`）も示す |
| `/agent-runs/{id}` | 結果、図、数値、測った事実、ターンの履歴、親と子の比較 |
| インボックス | `task` と `experiment` のカードに「承認して実行」を足す |
| ヘッダーとダッシュボード | 自分の番の件数。提案の件数とは分ける |
| 設定 | ワーカーの一覧と、トークンの作り方、導入の手順 |

Run の画面の操作は、`review` のとき次の3つを並べる。

- **フィードバックを送る**：続きとして直させる
- **追試する**：同じ条件か、条件を変えるかを選ぶ。`next_steps` から下書きを作れる
- **完了にする**：ログのノートに書く

`failed` と `interrupted` では「続きから再開」、終わった Run では「追試する」を出す。`needs_input` は、回答の画面（PR4）ができるまで、質問の表示と中止だけになる。

結果の Markdown は、エージェントが書いた文なので、生の HTML は文字のまま示し、リンクは http(s) だけを開けるようにする。文の中の画像は読み込まない。

画面の更新は、`running` か `queued` の Run を開いている間は10秒ごと、`waiting_job` では1分ごと（中止を頼んだ後は10秒ごと）。それ以外は、提案と同じく、フォーカスと画面の移動で取り直す。新着は、既存のデイリーダイジェストに「エージェントの結果」の欄を足す。すぐに届く通知は、Web Push を作るときに合わせて考える。

---

## 実装前に確かめること

公式の文書と SDK の型定義で確かめたが、API キーのある PC でまだ動かしていない。**PR1 の前に、小さい試作で確かめる。** 1つでも違えば、この文書を直してから進む。

途中の結果（2026-12-23）: Linux のコンテナで、本物の SDK（Python 0.2.204）とサンドボックスを、台本どおりに答える偽の API につないで動かした。2〜7 の仕組みは設計どおりに動いた。`/mnt/c` と `powershell.exe` はコンテナに無いので、5 のその部分は確かめていない。本物のモデルと WSL での確認（1〜9）はこれから行う。

1. Console のリンクした組織の API キーで SDK を動かすと、毎月のクレジットから引かれる。
2. `defer` で終わったセッションを、プロセスを起動し直した後に、回答を付けて再開できる。`output_format` と一緒に使っても、最後に `structured_output` が返る。
3. `permission_mode="default"` と `can_use_tool` で、`AskUserQuestion` が使え、許していない操作は断られる。
4. `sandbox.credentials.envVars` の `deny` で、`Bash` から API キーが見えない。`/proc` から親プロセスの環境も読めない。
5. 読める範囲を絞った状態で、元のフォルダを読めて、書けない。`/mnt/c` と `powershell.exe` は使えない。
6. `uv` の Python の環境が、作業コピーの中で動く。対象のプロジェクトそれぞれで、テストか小さい計算を1つ通す。
7. サブモジュールのあるリポジトリの作業コピーを作れる。
8. GPU を使うなら、サンドボックスの中から見えるか（WSL では `/dev/dxg`）。**見えなければ、GPU の計算はすべてジョブとして動かす。** 文書に記載がなかった。
9. タスクスケジューラから起動したワーカーが、端末を閉じても、Windows のスリープから戻っても動き続ける。

---

## PR 分割

| PR | リポジトリ | 内容 | できるようになること |
|---|---|---|---|
| **0. 試作** | — | 上の確認。コードは本体に入れず、結果をこの文書に書く | 前提が正しいと分かる |
| **1. 土台**（実装済み） | HC | マイグレーション、モデル、Web API、ワーカー用 API、スコープとプリセット、リース切れのジョブ、バックアップ、監査ログの間引き | `curl` で一連の流れを通せる |
| **2. ワーカー** | RD | `distiller work`。設計書、1つずつ実行、結果、図、フィードバックでの再開、中止、上限、`doctor`、`fetch`、タスクスケジューラへの登録。ロードマップの「常駐しない」と「独立した検証と探索」の節を直す | PC で実際に動く |
| **3. 画面**（実装済み） | HC | 依頼、一覧、詳細、フィードバック、追試、親子の数値の比較、完了、設定 | **HC だけで、指示・確認・フィードバック・追試ができる** |
| **4. 質問** | 両方 | `defer` と回答の画面 | 途中で相談できる |
| **5. ジョブ** | 両方 | `submit_job`、承認、監視と復帰 | 数時間の計算を任せられる |
| **6. 提案とのつなぎ** | HC | 「承認して実行」、ダイジェストの欄 | 提案から検証までがつながる |

RD は ResearchDistillator。

- PR3 までで、最初の目的は満たせる。
- PR1 のマイグレーションは、先に本番の DB に手で当てる。新しい API は `note_attachments` を読むたびに `run_id` も読むので、**当てる前に出すと、画像の添付と表示が失敗する。**
- 手元の計算が10分を超えるのが普通なら、PR5 を PR4 より先にする。

---

## テスト

### API

- 状態：表にない移り方は 409。二重の送信でターンが増えない。他人の Run は 404。
- 権限：エージェントトークンでは Web API を呼べない。`runs:execute` が無いと 403。別のワーカーの Run は 404。`runs:execute` だけのトークンで、ノートやタスクを読めない。
- 確保：2つの同時の確保で同じ Run を渡さない（Postgres の CI ジョブ）。リース切れで `interrupted` になり、勝手に `queued` に戻らない。古い `lease_id` は 409。
- 監査ログ：空の `claim` と成功した `heartbeat` は残らず、失敗は残る。
- 図：確認待ちの図が7日を過ぎても消えない。Run を消すと、参照のない図は消える。
- 完了：ノートへの追記と状態の変更が1つのトランザクションになる。`logs` に行が増えない。
- 追試：親の結論を渡さない設定のとき、確保の応答のどこにも親の `result` が無い。
- バックアップ：復元で、動きかけの Run が `interrupted` になる。

### ワーカー

SDK を偽物に差し替え、費用をかけずに確かめる。

- API キーが無い、設定の権限が緩い、サンドボックスが使えないときは、動かずに終わる。
- エージェントに渡す環境に、HC のトークンが無い。
- `is_error` が true の `success` を、成功として扱わない。
- 結果を送る前に落ちても、起動し直すと1回だけ送られる。
- 作業コピーと成果物の置き場の外を指す図（シンボリックリンクを含む）を送らない。
- 元のリポジトリに、ブランチも変更も残らない。Run の後に `distiller audit` を実行しても、差が出ない。
- Run が動いている間も、03:00 の実行が飛ばされない。
- 中止で、ジョブの子プロセスまで止まる。

### 画面

- 状態ごとに、出る操作が合っている。失敗したとき、書いたフィードバックが残る。
- 結果の Markdown の、生の HTML と `javascript:` のリンクが動かない。

---

## 完了条件

PR3 まで：

1. スマートフォンの HC からタスクを依頼し、PC に触らずに、結果と図を HC で読める。
2. フィードバックを送ると、前の文脈を引き継いで直る。
3. 同じ条件の追試が、親の結論を見せずに動き、2つの数値を並べて見られる。
4. 完了にすると、ログのノートに結果が残る。
5. 実行中に PC を落としても、二重に動かず、「続きから」で再開できる。
6. Console で、費用が毎月のクレジットから引かれている。

## 決まったこと

- 実行する場所（2026-12-23）: WSL。Distiller が HC のプロジェクトに結び付けているフォルダと同じ場所。
- ワーカーの起動（2026-12-23）: 常駐させる。5分ごとに起動して待ち行列を見る形にはしない。依頼がすぐ始まり、中止もすぐ伝わるため。
- データの送信（2026-12-23）: 対象のプロジェクトの内容を、Anthropic の API に送ってよい。
- 費用の上限（2026-12-23）: 1ターンの上限の目安を 5 ドルから 10 ドルに上げる。月の上限は、毎月のクレジット（100 ドル）に収まるよう 80 ドルのまま。
- クレジットの準備（2026-12-23）: プランと Console の組織のリンクは済んでいる。
