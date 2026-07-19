# claude — Claude Code セキュリティ設定

Claude Code の設定ディレクトリ（`~/.claude`）や作業対象リポジトリを安全に保つための
設定一式です。目的は、**API キーなどの秘密情報が会話・コミット・外部送信を通じて
漏れるのを防ぐ**こと。単一の対策に頼らず、信頼度の異なる層を重ねる
「多層防御（defense in depth）」の構成になっています。

## 脅威モデル

Claude Code はユーザーの代わりにファイルを読み、シェルコマンドを実行できます。
主なリスクは2つ:

1. 秘密を含むファイル（`.env`、秘密鍵、`~/.claude/.credentials.json` など）が
   会話に取り込まれ、表示されたり外部に送られたりする。
2. バージョン管理されている dotfiles リポジトリに、認証情報やマシン固有の
   状態を誤ってコミットしてしまう。

これを「**入口（読み取り）**」「**出口（送信）**」「**コミット**」の3面で防ぎます。

## 防御レイヤー（信頼度が高い順）

| # | レイヤー | ファイル | 説明 |
|---|----------|----------|------|
| 1 | OS パーミッション | `setup.sh` | `chmod 700 ~/.claude`、認証ファイルを `600`。Claude Code の挙動に依存しない唯一の層。 |
| 2 | PreToolUse フック | `hooks/protect_sensitive_files.py` | Read/Edit/Write **と Bash** の全呼び出しを検査。秘密パスへのアクセスを拒否し、出口（秘密ダンプの拒否・送信の確認）も守る。`cat .env` を止められる唯一の層。 |
| 3 | `permissions.deny` | `settings.json` / `settings.project.json` | 宣言的な拒否ルール。ただし `Read` ツールしか守らず、バージョンによって不具合もあるため補助扱い。 |
| 4 | プロンプトのルール | `security-guidelines.md` | `CLAUDE.md` に貼る「絶対にやってはいけないこと」一覧。強制力はないが毎セッションの前提を作る。 |
| 5 | `.gitignore` | `gitignore.sample` | 認証情報や状態を dotfiles リポジトリから除外。 |
| 6 | コミット前スキャン | `git-hooks/pre-commit` | 秘密を含むコミットを物理的に止める（自前・依存なし）。 |
| 7 | 監査 | `audit.sh` | ディスク上に既にある秘密を grep で洗い出す。 |

## ファイル一覧

| ファイル | 説明 |
|----------|------|
| `hooks/protect_sensitive_files.py` | PreToolUse フック。`.env`・`*.pem`・`*.key`・`.ssh/`・`.aws/`・`secrets/`・認証情報などへのアクセスを拒否。Bash のインライン参照や出口（送信）も検査。エラー時は fail-open（セッションを壊さない）。 |
| `settings.json` | **ホーム用**サンプル（`~/.claude/settings.json`）。フック登録＋`permissions.deny`。フックのパスは `$HOME` 基準。 |
| `settings.project.json` | **プロジェクト用**サンプル（`<repo>/.claude/settings.json`）。フックのパスは `$CLAUDE_PROJECT_DIR` 基準。 |
| `security-guidelines.md` | `CLAUDE.md` に追記する禁止事項リスト。 |
| `gitignore.sample` | `~/.claude` をバージョン管理する際の推奨 `.gitignore`。 |
| `setup.sh` | OS パーミッション適用＋フック導入。既存の `settings.json` は上書きしない。 |
| `audit.sh` | ディレクトリ（既定 `~/.claude`）を秘密文字列でスキャン。 |
| `git-hooks/pre-commit` | 自前の秘密スキャナ。ステージ済み差分と追加ファイル名を検査し、秘密があればコミットを中止。 |

---

# 導入方法

用途に応じて **A（ホーム）** か **B（プロジェクト）** を選びます。両方併用も可能で、
その場合はプロジェクト設定がホーム設定に上書き・追加されます。
**C（pre-commit）** は git の話なので A/B とは独立に、リポジトリごとに設定します。

設定の優先順位（強い順）:
`managed > コマンドライン引数 > プロジェクト(.claude/settings.json / .local) > ユーザー(~/.claude/settings.json)`

## A. ホームディレクトリに入れる（全プロジェクト共通）

すべての作業に一括で効かせたいとき。

```bash
# リポジトリのルートから:
./claude/setup.sh
```

`setup.sh` が行うこと:

1. `chmod 700 ~/.claude`、`~/.claude/.credentials.json` と `~/.claude.json` を `600`。
2. `hooks/protect_sensitive_files.py` を `~/.claude/hooks/` に配置。
3. `~/.claude/settings.json` が無ければサンプルを配置。**既にあれば上書きせず**、
   `permissions.deny` と `hooks.PreToolUse` を手動マージするよう案内。

手動で入れる場合:

```bash
mkdir -p ~/.claude/hooks
cp claude/hooks/protect_sensitive_files.py ~/.claude/hooks/
chmod 700 ~/.claude/hooks/protect_sensitive_files.py
cp claude/settings.json ~/.claude/settings.json   # 既存があればマージ
```

続いてプロンプトのルールを追記し、既存の秘密をスキャン:

```bash
cat claude/security-guidelines.md >> ~/.claude/CLAUDE.md   # 中のコードブロックを追記
./claude/audit.sh
```

ホーム用の `settings.json` では、フックを `$HOME` の絶対パスで呼びます:

```json
"command": "python3 \"$HOME/.claude/hooks/protect_sensitive_files.py\""
```

## B. プロジェクトに入れる（そのリポジトリだけ）

特定のプロジェクトにだけ効かせたいとき。チームで共有するなら `.claude/settings.json`
（コミットする）、自分だけなら `.claude/settings.local.json`（gitignore 推奨）を使います。

```bash
# 対象プロジェクトのルートで:
mkdir -p .claude/hooks
cp /path/to/my-settings/claude/hooks/protect_sensitive_files.py .claude/hooks/
cp /path/to/my-settings/claude/settings.project.json .claude/settings.json
# 自分専用にしたい場合は settings.local.json にして .gitignore に追加
```

プロジェクト用の `settings.project.json` では、フックを `$CLAUDE_PROJECT_DIR` 基準で
呼びます（Claude Code がプロジェクトルートを指す環境変数を渡します）:

```json
"command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/hooks/protect_sensitive_files.py\""
```

プロジェクト単位の禁止事項は、そのリポジトリの `./CLAUDE.md` に
`security-guidelines.md` の内容を追記します。

> メモ: 共有設定（`.claude/settings.json`）に置くと、リポジトリを clone した全員に
> 適用されます。個人的な上書きは `.claude/settings.local.json` に置き、`.gitignore`
> に入れてください（`gitignore.sample` 参照）。

## C. pre-commit 秘密スキャナ（git フック）

秘密を含むコミットを物理的に止めます。`.git/hooks` はバージョン管理されないため、
`core.hooksPath` でこのリポジトリ内のフックディレクトリを指すのが手軽です。

**そのリポジトリだけで有効化:**

```bash
# 対象リポジトリ内で（my-settings への絶対パスを指定）
git config core.hooksPath /path/to/my-settings/claude/git-hooks
```

**全リポジトリで既定にする（新規 clone/init に自動適用）:**

```bash
git config --global init.templateDir /path/to/my-settings/claude
# 既存リポジトリには core.hooksPath を個別設定するか、フックをコピー
```

**プロジェクトに同梱して配布したい場合:** `claude/git-hooks/pre-commit` を
リポジトリ内（例 `.githooks/pre-commit`）にコピーして commit し、各自に
`git config core.hooksPath .githooks` を実行してもらいます。

動作と回避:

- ステージ済み差分の**追加行**と、**追加されるファイル名**だけを検査します（既存分は対象外）。
- 検知対象: Anthropic/OpenAI/AWS/GitHub/Google/Slack のトークン形式、秘密鍵ブロック、
  `api_key = "..."` 等の代入、`.env`/`*.pem`/`*.key` 等の秘密ファイルのコミット。
- 誤検知はその行に `# pragma: allowlist secret` を付けて除外。
- 緊急回避は git 標準の `git commit --no-verify`。

> 重要: pre-commit は `--no-verify` でバイパスできるため、本当の強制にはサーバ側の
> 対策（**GitHub Secret Scanning / Push Protection** や CI の gitleaks 等）と
> 併用してください。ローカル（早期検知）＋サーバ（強制）の二段構えが定石です。

---

# フックの動作範囲

## 出口（送信）ガード

読み取りを塞ぐだけでは不十分で、読めてしまった秘密を「送らせない」対策も必要です。
フックは Bash コマンドについて次を検査します:

- **拒否（deny）** — あからさまな秘密ダンプ: `env` / `printenv`（環境変数の一括出力）、
  `export -p`、`echo $API_KEY` / `printf "%s" "$TOKEN"`。
- **確認（ask）** — データを外へ送り得るもの: `curl --data` / `-F` / `-T` / `-X POST`、
  `wget --post-file`、`nc`、`scp`/`sftp`、リモート宛 `rsync`。人間が確認してから実行。

日常操作はそのまま通します: `curl URL` の GET・`-o` ダウンロード、`wget file`、
`env FOO=bar cmd`、`/usr/bin/env python`、`echo $HOME`、`printenv PATH`、
ローカルの `rsync` など。

## フックにできないこと

フックが見えるのはツールのペイロード（Bash では**コマンド文字列**）だけで、
プログラムが実行時に何を読むかまでは分かりません:

- 止められる: `cat ~/.env`、`python -c "print(open('.env').read())"`
  （コマンド行に秘密パスが現れる。クォート内のインライン参照も検出）。
- **止められない**: `uv run leak.py` や `python script.py` のように、ファイル名が
  スクリプト内にあり実行時に読まれる場合。コマンド行に現れないため原理的に不可。
  ここは OS パーミッションとサンドボックスで担保します。

## ホームディレクトリと `~` の話

`permissions.deny` の glob はプロジェクトディレクトリ基準で評価されるため、
`**/.ssh/**` だけでは `~/.ssh/id_rsa` のような絶対パスを確実にはカバーできません。
2つで対処しています:

- **フック**が `~` を展開し、`.ssh/` などのパス断片を深さに関係なくマッチさせるため、
  `~/.ssh/…`・`~/.aws/…`・`~/.env` はブロックされます（信頼すべき層）。
- `settings.json` にも保険として `~/` 起点の明示ルール（`Read(~/.ssh/**)` など）を追加。

---

# 検証方法

フックが秘密の読み取りを拒否することを確認:

```bash
echo '{"tool_name":"Read","tool_input":{"file_path":"/home/me/.env"}}' \
  | python3 ~/.claude/hooks/protect_sensitive_files.py
# -> deny の JSON を出力

echo '{"tool_name":"Read","tool_input":{"file_path":"/home/me/notes.md"}}' \
  | python3 ~/.claude/hooks/protect_sensitive_files.py
# -> 何も出力せず exit 0（許可）
```

pre-commit スキャナの確認（使い捨てリポジトリで）:

```bash
git init /tmp/pctest && cd /tmp/pctest
git config core.hooksPath /path/to/my-settings/claude/git-hooks
printf 'k = "AKIAIOSFODNN7EXAMPLE"\n' > bad.py && git add bad.py
git commit -m test   # -> 秘密を検知してコミット中止
```

---

# 注意点・限界

- フックと deny ルールはパターンベースです。よくある秘密ファイルは網羅しますが
  完全ではありません。秘密を珍しい場所に置かないことも重要です。
- `permissions.deny` の挙動はバージョンで揺れます。単体で頼らず、フックと OS
  パーミッションを主軸にしてください。
- pre-commit スキャナは高シグネチャなトークン形式中心で、取りこぼし（false
  negative）はあり得ます。CI やサーバ側スキャンと併用してください。
- 送信系を全面的に遮断したい場合は、`permissions.deny` に `"Bash(curl:*)"`
  （や `wget`）を追加できます。日常操作の妨げになるためサンプルには含めていません。
