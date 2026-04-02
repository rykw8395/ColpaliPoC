# 🪟 Windows セットアップガイド

Windows環境で ColPali 検索システムをローカル動作させる完全ガイドです。

---

## ⚡ クイックスタート（3ステップ）

### ステップ1: Python をインストール

1. https://www.python.org/downloads/ から **Python 3.11以上**をダウンロード
2. インストール時に **「Add Python to PATH」に必ずチェック** ✅
3. 完了

### ステップ2: セットアップ実行

**コマンドプロンプトを開く**（Windowsキー + R → `cmd` と入力 → Enter）

```cmd
cd C:\Users\{ユーザー名}\Desktop\colpali-app
setup.bat
```

10〜15分待つ（自動で環境構築）

### ステップ3: サーバー起動

```cmd
start_server.bat
```

ブラウザで http://localhost:8000 を開く → 完了！ 🎉

---

## 📋 システム要件

- **Windows 10/11** (64bit)
- **メモリ**: 8GB以上推奨（16GB以上が理想）
- **ストレージ**: 5GB以上の空き容量
- **インターネット接続**: 初回セットアップ時に必要

---

## 🔧 詳細セットアップ手順

### ステップ1: Python のインストール

#### 1-1. Python 3.11 以上をインストール

1. **Python 公式サイト**にアクセス:
   - https://www.python.org/downloads/

2. **Download Python 3.11.x** をクリックしてダウンロード

3. インストーラーを実行
   - ⚠️ **重要**: 「**Add Python to PATH**」に**必ずチェック**を入れる
   - 「Install Now」をクリック

4. インストール完了後、**PowerShell** または **コマンドプロンプト** を開いて確認:
   ```powershell
   python --version
   ```
   → `Python 3.11.x` と表示されればOK

#### 1-2. Python が正しくインストールされているか確認

```powershell
# Python のバージョン確認
python --version

# pip のバージョン確認
pip --version
```

---

### ステップ2: セットアップ実行

**推奨方法: コマンドプロンプトを使う**

1. **Windowsキー + R** を押す
2. `cmd` と入力してEnterを押す
3. プロジェクトフォルダに移動:
   ```cmd
   cd C:\Users\{ユーザー名}\Desktop\colpali-app
   ```
4. セットアップバッチを実行:
   ```cmd
   setup.bat
   ```

`setup.bat` が自動的に以下を実行します:
- Python 仮想環境の作成
- 依存パッケージのインストール（10〜15分）

**⚠️ PowerShell実行エラーが出た場合**

PowerShellでスクリプト実行エラーが出る場合は、**コマンドプロンプト（cmd）** を使ってください。

または、PowerShellで以下を実行:
```powershell
Set-ExecutionPolicy -ExecutionPolicy Bypass -Scope Process -Force
```

---

### ステップ3: LLM 設定（オプション - AI要約を使う場合）

AI要約機能を使用する場合は、LLMのAPIキーを取得します。

#### 4-1. Google Gemini（推奨・無料枠あり）

1. **Google AI Studio**にアクセス:
   - https://aistudio.google.com/app/apikey

2. Googleアカウントでログイン

3. 「**Create API key**」をクリック

4. APIキー（`AIzaSyC...` 形式）をコピーして保存

#### 4-2. その他のLLMプロバイダー

- **OpenAI GPT-4** (有料): https://platform.openai.com/api-keys
- **Anthropic Claude** (有料): https://console.anthropic.com/settings/keys

**💡 ヒント**: 後でブラウザから設定できるので、今は不要です。

---

## ▶️ サーバーの起動方法（2回目以降も同じ）

### 簡単起動（推奨）

1. **コマンドプロンプトを開く**（Windowsキー + R → `cmd`）
2. プロジェクトフォルダに移動:
   ```cmd
   cd C:\Users\{ユーザー名}\Desktop\colpali-app
   ```
3. サーバー起動:
   ```cmd
   start_server.bat
   ```
4. ブラウザで http://localhost:8000 を開く

**✅ 起動成功のメッセージ:**
```
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
============================================================
ColPali Model Loading...
Model: vidore/colqwen2-v1.0
============================================================
Model Loaded Successfully!
```

### アクセス先URL

- **メインページ**: http://localhost:8000
- **設定ページ**: http://localhost:8000/settings.html
- **履歴ページ**: http://localhost:8000/history.html
- **アーキテクチャ資料**: http://localhost:8000/docs/architecture.html
- **スコアリング解説**: http://localhost:8000/docs/scoring-explanation.html

---

## 🛑 サーバーの停止方法

PowerShell またはコマンドプロンプトで **`Ctrl + C`** を押す

---

## 🎯 初回起動後の使い方

### 1️⃣ LLM設定（AI要約を使う場合）

1. ブラウザで http://localhost:8000/settings.html を開く

2. **LLMモデルを登録**:
   - サービス: 「Google Gemini」
   - モデル: 「Gemini 1.5 Flash」
   - APIキー: 取得したAPIキー（`AIzaSyC...`）
   - 表示名: 任意（例: Gemini Flash）

3. 「➕ 追加」をクリック

### 2️⃣ ファイルのアップロード

1. http://localhost:8000 を開く

2. PDF / PowerPoint / 画像ファイルをドラッグ&ドロップ

3. インデックス化が完了するまで待つ（数分）

### 3️⃣ 検索の実行

1. 検索ボックスに自然言語で質問を入力
   - 例: 「業務フローについて教えて」
   - 例: 「セキュリティポリシーはどこ?」

2. LLMモデルを選択（オプション）

3. 「検索」ボタンをクリック

4. 結果が表示されます

---

## ⚠️ トラブルシューティング

### 問題1: `python: command not found`

**原因**: Python がインストールされていないか、PATHが通っていない

**解決策**:
1. Python を再インストール（「Add Python to PATH」にチェック）
2. または、環境変数に Python を手動で追加

**確認方法**:
```powershell
# Python のパスを確認
where python
```

---

### 問題2: `.\venv\Scripts\Activate.ps1 cannot be loaded`

**原因**: PowerShell のスクリプト実行ポリシーが制限されている

**解決策**:
```powershell
# PowerShell を管理者として実行
Set-ExecutionPolicy RemoteSigned -Scope CurrentUser
```

または、代わりに `activate.bat` を使用:
```powershell
.\venv\Scripts\activate.bat
```

---

### 問題3: `pip install` でエラーが出る

**原因**: ネットワーク接続の問題、またはPython環境の問題

**解決策1**: pip をアップグレード
```powershell
python -m pip install --upgrade pip
```

**解決策2**: タイムアウトを延長
```powershell
pip install -r requirements.txt --timeout 300
```

**解決策3**: 1つずつインストール
```powershell
pip install fastapi
pip install uvicorn[standard]
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install transformers
pip install colpali-engine
```

---

### 問題4: `Address already in use` (ポート8000が使われている)

**原因**: 別のアプリケーションがポート8000を使用中

**解決策**: 別のポートを使用
```powershell
uvicorn app:app --host 0.0.0.0 --port 8080 --reload
```
→ ブラウザで http://localhost:8080 にアクセス

---

### 問題5: モデルのダウンロードが遅い/失敗する

**原因**: Hugging Face からのモデルダウンロードに時間がかかる

**解決策**:
- インターネット接続を確認
- 初回起動時は10〜20分かかる場合があります（モデルサイズ: 約3GB）
- 辛抱強く待つ

**ダウンロード先**: `C:\Users\{ユーザー名}\.cache\huggingface\`

---

### 問題6: メモリ不足エラー

**原因**: RAM容量が不足している

**解決策**:
1. 他のアプリケーションを閉じる
2. GPUを使用する場合は、CUDA対応のPyTorchをインストール

**GPU版のインストール（NVIDIA GPU がある場合）**:
```powershell
pip uninstall torch torchvision
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu118
```

---

### 問題7: ブラウザでページが開かない

**原因**: サーバーが起動していない、またはURL が間違っている

**解決策**:
1. PowerShell でサーバーが起動しているか確認
2. `http://localhost:8000` が正しいか確認
3. ファイアウォールの設定を確認

---

## 🔧 システム要件の詳細

### 最小要件
- **CPU**: Intel Core i3 以上 / AMD Ryzen 3 以上
- **RAM**: 8GB
- **ストレージ**: 5GB（モデル含む）
- **OS**: Windows 10/11 (64bit)

### 推奨要件
- **CPU**: Intel Core i5 以上 / AMD Ryzen 5 以上
- **RAM**: 16GB以上
- **ストレージ**: 10GB以上（SSD推奨）
- **GPU**: NVIDIA GPU（CUDA 11.8対応）- オプション

---

## 📂 フォルダ構成

セットアップ後のフォルダ構成:

```
C:\Users\{ユーザー名}\Desktop\colpali-app\
├── venv/                       # Python仮想環境
│   ├── Scripts/
│   │   ├── activate.bat        # アクティベート（コマンドプロンプト用）
│   │   ├── Activate.ps1        # アクティベート（PowerShell用）
│   │   ├── python.exe
│   │   └── uvicorn.exe
│   └── Lib/                    # インストールされたパッケージ
│
├── data/                       # 自動生成されるデータフォルダ
│   ├── index.json             # ページ埋め込みベクトル
│   ├── metadata.json          # ファイルメタデータ
│   └── history.json           # 検索履歴
│
├── app.py                      # FastAPIバックエンド
├── index.html                  # メインページ
├── settings.html               # 設定ページ
├── history.html                # 履歴ページ
├── architecture.html           # アーキテクチャ資料
├── scoring-explanation.html    # スコアリング解説
├── requirements.txt            # 依存パッケージリスト
├── README.md                   # プロジェクト説明
├── WINDOWS_SETUP.md            # このファイル
└── start_server.bat            # 起動用バッチファイル（作成）
```

---

## 🔄 アップデート手順

新しいバージョンに更新する場合:

```powershell
# 1. プロジェクトフォルダに移動
cd C:\Users\{ユーザー名}\Desktop\colpali-app

# 2. 仮想環境をアクティベート
.\venv\Scripts\Activate.ps1

# 3. 依存パッケージを更新
pip install --upgrade -r requirements.txt

# 4. サーバーを再起動
uvicorn app:app --host 0.0.0.0 --port 8000 --reload
```

---

## 🗑️ アンインストール方法

システムを完全に削除する場合:

1. **サーバーを停止** (`Ctrl + C`)

2. **プロジェクトフォルダを削除**:
   ```powershell
   # PowerShell で実行
   Remove-Item -Recurse -Force C:\Users\{ユーザー名}\Desktop\colpali-app
   ```

3. **Hugging Face キャッシュを削除**（オプション）:
   ```powershell
   Remove-Item -Recurse -Force C:\Users\{ユーザー名}\.cache\huggingface
   ```

4. **Python 仮想環境のみ削除**（プロジェクトは残す）:
   ```powershell
   Remove-Item -Recurse -Force .\venv
   ```

---

## 📞 サポート & 問い合わせ

問題が解決しない場合は、以下の情報を含めて問い合わせてください:

1. **Windows バージョン**: `winver` コマンドで確認
2. **Python バージョン**: `python --version`
3. **エラーメッセージ**: 完全なエラーログをコピー
4. **実行したコマンド**: どのコマンドでエラーが発生したか

---

## 🎉 セットアップ完了！

お疲れ様でした！これで Windows ローカル環境で ColPali 検索システムが動作するようになりました。

次のステップ:
1. ✅ ファイルをアップロード
2. ✅ LLM設定（オプション）
3. ✅ 検索を実行
4. ✅ 結果を確認

何か問題があれば、トラブルシューティングセクションを参照してください。

Happy Searching! 🔍✨
