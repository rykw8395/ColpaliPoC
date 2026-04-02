# 🏠 Ollama セルフホスト統合ガイド

## 概要

**Ollama**を使用することで、ColPali検索システムを**完全無料・APIキー不要・セルフホスト**で運用できます。

Qwen2-VL、LLaVA、Llama 3.2 Visionなどの最新Vision Language Model（VLM）をローカルで実行し、プライバシーを保ちながらAI機能を利用できます。

---

## ✅ メリット

| 項目 | Ollama（セルフホスト） | クラウドAPI（Gemini/OpenAI） |
|------|----------------------|---------------------------|
| **コスト** | 完全無料 | 有料（無料枠あり） |
| **APIキー** | 不要 | 必要 |
| **プライバシー** | データは完全にローカル | データは外部サーバーへ送信 |
| **レート制限** | なし | あり（無料枠: 1分間15回など） |
| **オフライン** | 可能（モデルDL後） | 不可 |
| **セットアップ** | 初回のみ時間がかかる | APIキー取得のみ |

---

## 🚀 セットアップ手順

### ステップ1: Ollamaのインストール

#### macOS
```bash
# Homebrewでインストール（推奨）
brew install ollama

# または、公式サイトからdmgをダウンロード
# https://ollama.com
```

#### Linux
```bash
# 公式インストールスクリプト
curl -fsSL https://ollama.com/install.sh | sh
```

#### Windows
1. https://ollama.com にアクセス
2. 「Download for Windows」をクリック
3. インストーラーを実行

---

### ステップ2: Qwen2-VLモデルのダウンロード

Qwen2-VL（Qwen2.5 Vision Language Model）は、Alibaba Cloudが開発した高精度VLMです。日本語にも対応しています。

```bash
# Qwen2-VL 7B（推奨、バランス型）
ollama pull qwen2-vl:7b

# または、軽量版（低スペックPC向け）
ollama pull qwen2-vl:2b
```

**ダウンロード時間の目安:**
- `qwen2.5-vl` または `qwen2.5-vl:7b`: 約4.7GB → 5〜10分（回線速度による）
- `qwen2.5-vl:2b`: 約1.6GB → 2〜5分

**その他の推奨モデル:**
```bash
# LLaVA 7B（人気の高いVLM）
ollama pull llava:7b

# Llama 3.2 Vision 11B（最新のMeta製VLM）
ollama pull llama3.2-vision:11b

# MiniCPM-V 8B（軽量高精度）
ollama pull minicpm-v:8b
```

**ダウンロード確認:**
```bash
ollama list

# 出力例:
# NAME              ID            SIZE      MODIFIED
# qwen2.5-vl:latest abc123456     4.7 GB    2 minutes ago
```

---

### ステップ3: Ollamaサーバーの起動

#### macOS / Linux
```bash
# バックグラウンドで起動
ollama serve
```

または、macOSではアプリケーションとして自動起動します（ターミナル不要）。

#### Windows
Ollamaインストール後、自動的にバックグラウンドサービスとして起動します。

**動作確認:**
```bash
curl http://localhost:11434/api/version

# 出力例:
# {"version":"0.1.22"}
```

---

### ステップ4: ColPaliアプリで設定

1. **ColPaliアプリを起動**
   ```bash
   cd /Users/ryosuke/Desktop/colpali-app
   source venv/bin/activate
   uvicorn app:app --host 0.0.0.0 --port 8000 --reload
   ```

2. **設定ページにアクセス**
   - ブラウザで `http://localhost:8000/settings.html` を開く

3. **新しいモデルを追加**
   - **サービス**: `Ollama（ローカルVLM・無料・推奨）` を選択
   - **モデル**: `Qwen2-VL 7B（推奨・ローカル）` を選択
   - **APIキー / ベースURL**: 空欄のままでOK
     - 自動的に `http://localhost:11434` を使用
     - カスタムURL（リモートOllama）を使う場合のみ入力
   - **表示名**: 任意（例: `Ollama Qwen2-VL`）
   - 「➕ 追加」ボタンをクリック

4. **動作確認**
   - メインページ（`http://localhost:8000`）に戻る
   - 検索ボックス横のプルダウンに「Ollama Qwen2-VL」が表示される
   - ファイルをアップロードし、検索を実行
   - 統合回答が生成されればOK！

---

## 🎯 使い方

### 通常検索
1. ファイルをアップロード（PDF / PowerPoint / 画像）
2. 検索ボックスに質問を入力（例: 「業務フローについて教えて」）
3. LLMプルダウンで「Ollama Qwen2-VL」を選択
4. 「🔍 検索」ボタンをクリック
5. 18〜35秒で統合回答が表示されます

### ストリーミング検索（推奨）
1. 「⚡ ストリーミング表示（リアルタイム）」にチェック
2. 検索を実行
3. 2〜3秒で参照ページが表示され、回答がリアルタイムで生成されます

---

## ⚙️ 高度な設定

### リモートOllamaサーバーを使用する

複数のPCでOllamaを共有する場合：

**Ollamaサーバー側（Linux/macOS）:**
```bash
# 外部アクセスを許可
OLLAMA_HOST=0.0.0.0:11434 ollama serve
```

**ColPaliアプリ側:**
- 設定ページで「APIキー / ベースURL」に `http://<サーバーIP>:11434` を入力
- 例: `http://192.168.1.100:11434`

### モデルの切り替え

設定ページで複数のOllamaモデルを登録し、用途に応じて切り替えられます：

- **Qwen2-VL 7B**: バランス型、日本語対応
- **Qwen2-VL 2B**: 軽量・高速、低スペックPC向け
- **LLaVA 7B**: 英語に強い、人気のVLM
- **Llama 3.2 Vision 11B**: Meta製最新モデル、高精度

---

## 🛠️ トラブルシューティング

### エラー: `Ollamaサーバーに接続できません`

**原因**: Ollamaが起動していない

**解決策**:
```bash
# Ollamaを起動
ollama serve

# バックグラウンド実行（Linux/macOS）
nohup ollama serve &
```

### エラー: `model 'qwen2-vl:7b' not found`

**原因**: モデルがダウンロードされていない

**解決策**:
```bash
ollama pull qwen2-vl:7b
```

### 検索が遅い

**原因**: GPUが使用されていない、またはモデルが大きすぎる

**解決策**:
1. より軽量なモデルに切り替え（`qwen2-vl:2b`など）
2. GPU搭載マシンで実行（NVIDIA GPU推奨）
3. メモリを16GB以上に増設

### LLMスコアが0.00になる

**原因**: モデル名が間違っている、またはOllamaが応答していない

**解決策**:
1. ターミナルで確認:
   ```bash
   curl http://localhost:11434/api/tags
   ```
2. モデル名を確認し、設定ページで正しいモデル名を入力
3. Ollamaを再起動:
   ```bash
   pkill ollama
   ollama serve
   ```

---

## 📊 性能比較

| モデル | サイズ | 推論速度 | 精度 | 推奨用途 |
|--------|--------|----------|------|----------|
| Qwen2-VL 2B | 1.6GB | 非常に高速 | 中 | 低スペックPC、高速検索 |
| Qwen2-VL 7B | 4.7GB | 高速 | 高 | バランス型、日本語対応 |
| LLaVA 7B | 4.1GB | 高速 | 高 | 英語に強い |
| Llama 3.2 Vision 11B | 7.8GB | 中速 | 非常に高 | 高精度が必要な場合 |

---

## 📚 参考リンク

- **Ollama公式サイト**: https://ollama.com
- **Ollama GitHub**: https://github.com/ollama/ollama
- **Qwen2-VLモデルカード**: https://ollama.com/library/qwen2-vl
- **LLaVAモデルカード**: https://ollama.com/library/llava

---

## 🎉 まとめ

Ollamaを使えば、以下が実現できます：

1. ✅ **完全無料**: APIキー不要、外部サービス不要
2. ✅ **プライバシー保護**: データは完全にローカルで処理
3. ✅ **高速**: レート制限なし、並列処理可能
4. ✅ **柔軟性**: 複数モデルを自由に切り替え
5. ✅ **オフライン動作**: インターネット不要

セルフホストで安全・高速・無料なAI検索システムを構築しましょう！🚀
