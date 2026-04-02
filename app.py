import os
import io
import base64
import torch
import numpy as np
import fitz
import pickle
import json
import threading
import asyncio
import time
import re
import aiohttp  # 非同期HTTPリクエスト（並列処理用）
from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from PIL import Image, ImageDraw
from typing import List, Optional
import matplotlib
matplotlib.use('Agg')  # GUIなしでmatplotlibを使用
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from datetime import datetime

# JSON変換用ヘルパー関数
def convert_to_json_serializable(obj):
    """NumPy/PyTorch型をPython標準型に変換"""
    if isinstance(obj, (np.integer, np.int64, np.int32)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float64, np.float32)):
        return float(obj)
    elif isinstance(obj, np.ndarray):
        return obj.tolist()
    elif isinstance(obj, dict):
        return {k: convert_to_json_serializable(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [convert_to_json_serializable(item) for item in obj]
    else:
        return obj

# PowerPoint処理用（インストールされていない場合はエラーを表示）
try:
    from pptx import Presentation
    from pptx.util import Inches
    PPTX_AVAILABLE = True
except ImportError:
    PPTX_AVAILABLE = False
    print("⚠️  python-pptx がインストールされていません。PowerPointファイルは処理できません。")
    print("   インストール: pip install python-pptx")

# LLMライブラリは必要に応じて動的にインポート（UI設定のみ使用）
print("ℹ️  LLMプロバイダーはUI設定に基づいて動的に使用されます")
print("   対応: Google Gemini, OpenAI, Anthropic Claude")


app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# グローバル変数
model = None
processor = None
page_index = []
demo_mode = False
file_metadata = {}  # ファイル名をキーとして {pages: [], size: int, upload_time: str} を保存
search_history = []  # 検索履歴を保存
upload_cancel_flag = False  # キャンセルフラグ
boost_keywords_config = {}  # ブーストキーワード設定（外部ファイルから読み込み）
upload_progress = {  # アップロード進捗
    "is_uploading": False,
    "filename": "",
    "current_page": 0,
    "total_pages": 0,
    "percentage": 0
}

# LLM並列実行（完全並列化: Ollamaはローカルなので制限不要）

def compress_image_for_vlm(image_b64_original: str) -> str:
    """
    VLM検索用に画像を圧縮（1024px、品質90%: 精度優先）
    
    Args:
        image_b64_original: 元のBase64画像
    Returns:
        圧縮後のBase64文字列
    """
    try:
        from io import BytesIO
        
        image_bytes = base64.b64decode(image_b64_original)
        pil_image = Image.open(BytesIO(image_bytes))
        
        # VLM検索用: 1024px、品質90%（精度優先）
        max_dimension = 1024
        if max(pil_image.size) > max_dimension:
            ratio = max_dimension / max(pil_image.size)
            new_size = tuple(int(dim * ratio) for dim in pil_image.size)
            pil_image = pil_image.resize(new_size, Image.Resampling.LANCZOS)
        
        output_buffer = BytesIO()
        pil_image.convert("RGB").save(output_buffer, format="JPEG", quality=90, optimize=True)
        compressed_bytes = output_buffer.getvalue()
        
        return base64.b64encode(compressed_bytes).decode('utf-8')
    except Exception as e:
        return image_b64_original



def keyboard_listener():
    """キーボード入力を監視するスレッド"""
    global upload_cancel_flag
    
    print("\n" + "="*60)
    print("⌨️  キーボード監視スレッド起動")
    print("   アップロード中に 'q' + Enter でキャンセル可能")
    print("="*60 + "\n")
    
    while True:
        try:
            # ブロッキング読み込み（Enterキー待ち）
            line = input().strip().lower()
            
            if line == 'q':
                upload_cancel_flag = True
                print("\n" + "="*60)
                print("⚠️  アップロードキャンセルリクエストを検出しました")
                print("   処理済みページは保存されます")
                print("="*60 + "\n")
        except (EOFError, KeyboardInterrupt):
            # 標準入力が閉じられた場合は終了
            break
        except Exception as e:
            time.sleep(0.1)

# キーボード監視スレッドを起動
keyboard_thread = threading.Thread(target=keyboard_listener, daemon=True)
keyboard_thread.start()

def load_model():
    """ColPaliモデルをロード（MPS対応）"""
    global model, processor, demo_mode
    
    # 使用するモデル
    MODEL_NAME = "vidore/colqwen2-v1.0"
    
    try:
        print(f"\n{'='*60}")
        print(f"🔄 ColPaliモデルロード開始")
        print(f"   モデル: {MODEL_NAME}")
        print(f"{'='*60}\n")
        
        # デバイス自動検出（MPS > CPU）
        if torch.backends.mps.is_available():
            device = "mps"
            torch_dtype = torch.float32  # MPSはfloat32推奨
            print("🚀 Apple Silicon GPU（MPS）を検出！")
            print("   → GPUで高速化します（検索時間が約40秒短縮）\n")
        else:
            device = "cpu"
            torch_dtype = torch.float32
            print("⚠️  GPU未検出 - CPUで動作します\n")
        
        from colpali_engine.models import ColQwen2, ColQwen2Processor
        
        print("📦 Step 1: colpali_engine インポート完了")
        print(f"🔄 Step 2: モデルをロード中... ({MODEL_NAME})")
        print(f"   デバイス: {device.upper()}")
        print("   初回起動時は数分かかります（約9GB）\n")
        
        # モデルをロード（MPS対応）
        model = ColQwen2.from_pretrained(
            MODEL_NAME,
            torch_dtype=torch_dtype,
            device_map=device,
            trust_remote_code=True,
        ).eval()
        
        print("✅ Step 2 完了: モデルロード成功")
        print("🔄 Step 3: プロセッサーをロード中...")
        
        processor = ColQwen2Processor.from_pretrained(
            MODEL_NAME,
            trust_remote_code=True
        )
        
        print("✅ Step 3 完了: プロセッサーロード成功\n")
        print(f"{'='*60}")
        print(f"🎉 モデルロード完了！")
        print(f"✅ 実運用モードで起動しました")
        print(f"   モデル: {MODEL_NAME}")
        print(f"   デバイス: {device.upper()}")
        if device == "mps":
            print(f"   🚀 GPU高速化: 有効（検索時間 約40秒短縮）")
        print(f"{'='*60}\n")
        
        demo_mode = False
        
    except Exception as e:
        print(f"\n{'='*60}")
        print(f"❌ モデルロード失敗")
        print(f"{'='*60}")
        print(f"エラー詳細: {e}\n")
        import traceback
        traceback.print_exc()
        print(f"\n{'='*60}")
        print(f"⚠️  デモモードで起動します")
        print(f"   ダミーデータで動作確認が可能です")
        print(f"{'='*60}\n")
        demo_mode = True

async def expand_query_with_llm(query: str, llm_config: dict) -> list[str]:
    """
    LLMを使ってクエリを自動拡張（汎用的・メンテナンスフリー）
    
    ルールベースのクエリ拡張を完全に置き換える。
    LLMが文脈を理解して、自動的に最適な拡張クエリを生成する。
    
    利点:
    - ドメイン知識不要（LLMが自動で類義語・関連語を生成）
    - スケーラブル（新しいドメインにも自動対応）
    - メンテナンス不要（ルール追加不要）
    - コードが簡潔（50行程度）
    
    Args:
        query: 元のクエリ
        llm_config: LLM設定（provider, model_name, api_key）
    
    Returns:
        拡張クエリのリスト（元のクエリを含む、5〜8件）
    """
    print(f"\n🔍 LLMによるクエリ拡張を開始")
    print(f"   元のクエリ: {query}")
    
    try:
        provider = llm_config.get("provider")
        model_name = llm_config.get("model_name") or llm_config.get("model", "")
        api_key = llm_config.get("api_key", "")
        
        if not api_key:
            print("   ⚠️  APIキーが設定されていません。元のクエリのみ使用します。")
            return [query]
        
        # プロンプト：LLMにクエリ拡張を依頼
        prompt = f"""あなたは検索クエリの拡張専門家です。以下のクエリを5〜7個の異なる表現に拡張してください。

【元のクエリ】
{query}

【拡張の観点】
1. 類義語への置き換え（例：「大株主」→「主要株主」）
2. より具体的な表現（例：「女性活躍推進」→「女性管理職比率 目標」）
3. より抽象的な表現（例：「女性管理職比率」→「ダイバーシティ推進」）
4. 関連する専門用語の追加
5. 簡潔なキーワード版（重要語のみ）
6. 英語表現（必要に応じて）

【重要な制約】
- 元のクエリの意図を変えないこと
- 検索に適した簡潔な表現にすること
- 各拡張クエリは1行で出力すること
- 元のクエリは出力しないこと（自動で追加されます）
- 余計な説明や番号は付けないこと

【出力形式】
拡張クエリ1
拡張クエリ2
拡張クエリ3
...
"""
        
        # LLM API呼び出し
        if provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            
            # Geminiモデルを使用（テキストのみ、画像不要）
            model = genai.GenerativeModel(model_name or 'gemini-2.0-flash-exp')
            
            print(f"   🤖 Gemini ({model_name}) でクエリ拡張中...")
            response = model.generate_content(prompt)
            expanded_text = response.text.strip()
            
        elif provider == "openai":
            import openai
            openai.api_key = api_key
            
            print(f"   🤖 OpenAI ({model_name}) でクエリ拡張中...")
            response = openai.ChatCompletion.create(
                model=model_name or "gpt-4o",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.7,
                max_tokens=500
            )
            expanded_text = response.choices[0].message.content.strip()
            
        elif provider == "claude":
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            
            print(f"   🤖 Claude ({model_name}) でクエリ拡張中...")
            response = client.messages.create(
                model=model_name or "claude-3-5-sonnet-20241022",
                max_tokens=500,
                messages=[{"role": "user", "content": prompt}]
            )
            expanded_text = response.content[0].text.strip()
            
        else:
            print(f"   ⚠️  未対応のプロバイダー: {provider}")
            return [query]
        
        # LLMの出力を行ごとに分割
        expanded_queries = [q.strip() for q in expanded_text.split('\n') if q.strip()]
        
        # 元のクエリを先頭に追加
        all_queries = [query] + expanded_queries
        
        # 重複を削除
        all_queries = list(dict.fromkeys(all_queries))
        
        # 最大8件に制限
        all_queries = all_queries[:8]
        
        print(f"   ✅ クエリ拡張完了: {len(all_queries)}件")
        for i, q in enumerate(all_queries, 1):
            print(f"      {i}. {q}")
        
        return all_queries
        
    except Exception as e:
        print(f"   ⚠️  クエリ拡張エラー: {e}")
        print(f"   元のクエリのみ使用します。")
        return [query]

def load_boost_keywords_config():
    """
    ブーストキーワード設定を外部ファイルから読み込み
    
    汎用的な設定ファイルを使用することで、特定のドメインに依存せず、
    様々な検索トピックに対応可能にする。
    """
    global boost_keywords_config
    
    config_path = "boost_keywords_config.json"
    
    try:
        if os.path.exists(config_path):
            with open(config_path, "r", encoding="utf-8") as f:
                boost_keywords_config = json.load(f)
            
            # 有効なキーワードセットを統合
            active_sets = boost_keywords_config.get("active_sets", ["default"])
            all_keywords = []
            
            for set_name in active_sets:
                if set_name in boost_keywords_config["keyword_sets"]:
                    keywords = boost_keywords_config["keyword_sets"][set_name]["keywords"]
                    all_keywords.extend(keywords)
            
            # 重複を削除
            all_keywords = list(dict.fromkeys(all_keywords))
            boost_keywords_config["merged_keywords"] = all_keywords
            
            print(f"\n{'='*60}")
            print(f"✅ ブーストキーワード設定を読み込みました")
            print(f"{'='*60}")
            print(f"   設定ファイル: {config_path}")
            print(f"   有効なセット: {', '.join(active_sets)}")
            print(f"   キーワード総数: {len(all_keywords)}個")
            print(f"{'='*60}\n")
        else:
            # デフォルト設定（汎用的な重要語のみ）
            print(f"\n⚠️  ブーストキーワード設定ファイルが見つかりません: {config_path}")
            print(f"   デフォルト設定を使用します（汎用的な重要語）\n")
            
            boost_keywords_config = {
                "merged_keywords": ["目標", "戦略", "方針", "重要", "重点", "施策", "取り組み", "推進"],
                "boost_config": {
                    "boost_per_keyword": 0.05,
                    "max_boost_multiplier": 1.30,
                    "min_keyword_count_for_logging": 3
                }
            }
    
    except Exception as e:
        print(f"⚠️  ブーストキーワード設定の読み込みに失敗: {e}")
        print(f"   デフォルト設定を使用します\n")
        
        boost_keywords_config = {
            "merged_keywords": ["目標", "戦略", "方針", "重要", "重点", "施策", "取り組み", "推進"],
            "boost_config": {
                "boost_per_keyword": 0.05,
                "max_boost_multiplier": 1.30,
                "min_keyword_count_for_logging": 3
            }
        }

@app.on_event("startup")
async def startup():
    """アプリ起動時にモデルをロード"""
    load_model()
    
    # ブーストキーワード設定を読み込み
    load_boost_keywords_config()
    
    # インデックスを自動読み込み
    global page_index, file_metadata, search_history
    try:
        if os.path.exists("index_cache.pkl"):
            with open("index_cache.pkl", "rb") as f:
                page_index = pickle.load(f)
            print(f"✅ 保存されたインデックスを読み込みました（{len(page_index)}ページ）")
            
            # VLM検索用画像フィールドの存在確認
            if page_index and len(page_index) > 0:
                has_vlm = "image_b64_vlm" in page_index[0]
                if not has_vlm:
                    print(f"\n{'='*60}")
                    print(f"⚠️  重要: インデックスが古い形式です")
                    print(f"{'='*60}")
                    print(f"   VLM検索用画像が含まれていません。")
                    print(f"   以下の手順で対処してください：")
                    print(f"")
                    print(f"   1. サーバーを停止（Ctrl+C）")
                    print(f"   2. インデックスを削除: rm index_cache.pkl file_metadata.pkl")
                    print(f"   3. サーバーを再起動: python app.py")
                    print(f"   4. ブラウザでファイルを再アップロード")
                    print(f"")
                    print(f"   ※ 検索機能は引き続き使用可能ですが、最適な性能ではありません")
                    print(f"{'='*60}\n")
        
        # ファイルメタデータを読み込み
        if os.path.exists("file_metadata.pkl"):
            with open("file_metadata.pkl", "rb") as f:
                file_metadata = pickle.load(f)
            print(f"✅ ファイルメタデータを読み込みました（{len(file_metadata)}ファイル）")
        
        # 検索履歴を読み込み
        if os.path.exists("history_cache.json"):
            with open("history_cache.json", "r", encoding="utf-8") as f:
                search_history = json.load(f)
            print(f"✅ 検索履歴を読み込みました（{len(search_history)}件）")
    except Exception as e:
        print(f"ℹ️  データの読み込みに失敗: {e}")

class SearchRequest(BaseModel):
    query: str
    llm_config: Optional[dict] = None  # LLM設定（UI側で選択されたもの）
    use_streaming: bool = False  # ストリーミング表示を使用するか
    skip_integration: bool = False  # 統合回答生成をスキップ（参照ページのみ表示）

class LLMConfig(BaseModel):
    provider: str  # gemini, openai, claude
    model_name: str
    api_key: str
    display_name: str

class RenameRequest(BaseModel):
    old_filename: str
    new_display_name: str

# ファイル形式判定ヘルパー
def get_file_type(filename: str) -> str:
    """ファイル名から形式を判定"""
    ext = filename.lower().split('.')[-1]
    
    if ext == 'pdf':
        return 'pdf'
    elif ext in ['pptx', 'ppt']:
        return 'powerpoint'
    elif ext in ['png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp', 'tiff', 'tif']:
        return 'image'
    else:
        return 'unknown'

def get_supported_extensions() -> list:
    """対応している拡張子のリスト"""
    extensions = ['.pdf']
    
    if PPTX_AVAILABLE:
        extensions.extend(['.pptx', '.ppt'])
    
    extensions.extend(['.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.tiff', '.tif'])
    
    return extensions

def process_powerpoint(pptx_bytes: bytes, filename: str) -> list:
    """PowerPointファイルをスライド画像のリストに変換"""
    if not PPTX_AVAILABLE:
        raise HTTPException(
            status_code=500,
            detail="PowerPoint処理に必要なライブラリがインストールされていません"
        )
    
    try:
        # PowerPointを読み込み
        prs = Presentation(io.BytesIO(pptx_bytes))
        slides_images = []
        
        print(f"📊 PowerPointスライド数: {len(prs.slides)}")
        
        for slide_idx, slide in enumerate(prs.slides):
            # スライドを画像として保存（仮想的な処理）
            # 注: python-pptxは直接画像変換をサポートしていないため、
            # ここではプレースホルダー画像を作成します
            # 実際の変換にはLibreOfficeやPowerPoint COMオブジェクトが必要
            
            # スライドのテキストコンテンツを取得
            slide_text = []
            for shape in slide.shapes:
                if hasattr(shape, "text"):
                    slide_text.append(shape.text)
            
            # プレースホルダー画像を作成（テキストを含む）
            img = Image.new("RGB", (1280, 720), color=(255, 255, 255))
            draw = ImageDraw.Draw(img)
            
            # タイトル
            draw.text((50, 50), f"スライド {slide_idx + 1}", fill=(0, 0, 0))
            
            # テキストコンテンツ
            y_pos = 150
            for text in slide_text[:10]:  # 最初の10個のテキスト要素
                if text.strip():
                    # 長いテキストは切り詰め
                    display_text = text[:100] + "..." if len(text) > 100 else text
                    draw.text((50, y_pos), display_text, fill=(50, 50, 50))
                    y_pos += 40
            
            slides_images.append(img)
        
        return slides_images
    
    except Exception as e:
        print(f"❌ PowerPoint処理エラー: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"PowerPointファイルの処理中にエラーが発生しました: {str(e)}"
        )

def process_image(image_bytes: bytes, filename: str) -> list:
    """画像ファイルをPIL Imageに変換"""
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        return [img]
    except Exception as e:
        print(f"❌ 画像処理エラー: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"画像ファイルの処理中にエラーが発生しました: {str(e)}"
        )

@app.post("/upload")
async def upload_pdf(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    """各種ファイル（PDF、PowerPoint、画像）をアップロードしてページごとにインデックス化"""
    global upload_progress, upload_cancel_flag
    
    try:
        if not file.filename:
            raise HTTPException(status_code=400, detail="ファイル名が取得できません")
        
        # ファイル形式をチェック
        file_type = get_file_type(file.filename)
        if file_type == 'unknown':
            supported = ', '.join(get_supported_extensions())
            raise HTTPException(
                status_code=400, 
                detail=f"対応していないファイル形式です。対応形式: {supported}"
            )
        
        # ファイルデータを読み込み
        file_bytes = await file.read()
        file_size = len(file_bytes)
        
        if file_size == 0:
            raise HTTPException(status_code=400, detail="ファイルが空です")
        
        print(f"📁 ファイル受信: {file.filename} ({file_size} bytes)")
        
        # 進捗状態を初期化
        upload_progress["is_uploading"] = True
        upload_progress["filename"] = file.filename
        upload_progress["current_page"] = 0
        upload_progress["total_pages"] = 0
        upload_progress["percentage"] = 0
        upload_cancel_flag = False
        
        # バックグラウンドタスクとして処理を開始
        background_tasks.add_task(
            process_file_background,
            file.filename,
            file_bytes,
            file_size,
            file_type
        )
        
        # すぐにレスポンスを返す
        return {
            "message": f"{file.filename} の処理を開始しました",
            "filename": file.filename,
            "status": "processing"
        }
    
    except HTTPException:
        upload_progress["is_uploading"] = False
        raise
    except Exception as e:
        upload_progress["is_uploading"] = False
        print(f"❌ アップロードエラー: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"ファイルの処理中にエラーが発生しました: {str(e)}"
        )

def process_file_background(filename: str, file_bytes: bytes, file_size: int, file_type: str):
    """バックグラウンドでファイルを処理する関数"""
    global page_index, file_metadata, upload_cancel_flag, upload_progress
    
    try:
        # デモモードの場合はダミーデータを生成
        if demo_mode:
            # 進捗情報を設定（デモモードは瞬時に完了）
            upload_progress["total_pages"] = 3
            
            # ファイルごとのページリストを初期化
            if filename not in file_metadata:
                file_metadata[filename] = {"pages": [], "size": file_size, "upload_time": ""}
            
            for i in range(3):
                upload_progress["current_page"] = i + 1
                upload_progress["percentage"] = int((i + 1) / 3 * 100)
                
                page_data = {
                    "page_num": i + 1,
                    "filename": filename,
                    "image_b64": _generate_dummy_image(i + 1),
                    "embedding": torch.rand(196, 128)
                }
                page_index.append(page_data)
                file_metadata[filename]["pages"].append(i + 1)
            
            file_metadata[filename]["upload_time"] = datetime.now().isoformat()
            
            # メタデータ保存
            with open("file_metadata.pkl", "wb") as f:
                pickle.dump(file_metadata, f)
            
            # 進捗状態をリセット
            upload_progress["is_uploading"] = False
            upload_progress["percentage"] = 100
            
            print(f"✅ [デモモード] {filename} をインデックス化しました（3ページ）")
            return
        
        # 実際のファイル処理
        print("\n" + "="*60)
        print(f"📄 ファイル処理開始: {filename}")
        print(f"📊 ファイルサイズ: {round(file_size / (1024*1024), 2)} MB")
        print(f"📋 ファイル形式: {file_type.upper()}")
        print("="*60)
        
        # ファイル形式に応じて画像リストを取得
        images_list = []
        
        if file_type == 'pdf':
            # PDF処理
            doc = fitz.open(stream=file_bytes, filetype="pdf")
            total_pages = len(doc)
            print(f"\n📊 総ページ数: {total_pages}")
            
            # PDFページごとに画像とテキストを抽出
            pdf_texts = []  # ページごとのテキストを保存
            
            for page_num in range(total_pages):
                page = doc[page_num]
                
                # 画像抽出
                mat = fitz.Matrix(120/72, 120/72)
                pix = page.get_pixmap(matrix=mat)
                img_bytes = pix.tobytes("png")
                pil_image = Image.open(io.BytesIO(img_bytes)).convert("RGB")
                images_list.append(pil_image)
                
                # テキスト抽出（PyMuPDFのget_text()メソッドを使用）
                try:
                    page_text = page.get_text("text")  # プレーンテキストを抽出
                    # 空白・改行を整理
                    page_text = " ".join(page_text.split())
                    pdf_texts.append(page_text)
                except Exception as e:
                    print(f"⚠️  P.{page_num+1}のテキスト抽出失敗: {e}")
                    pdf_texts.append("")  # 空文字列を保存
            
            doc.close()
            print(f"✅ PDFテキスト抽出完了（{len(pdf_texts)}ページ）")
        
        elif file_type == 'powerpoint':
            # PowerPoint処理
            images_list = process_powerpoint(file_bytes, filename)
            total_pages = len(images_list)
            print(f"\n📊 総スライド数: {total_pages}")
            # PowerPointはテキスト抽出未対応（将来的に対応可能）
            pdf_texts = [""] * total_pages
        
        elif file_type == 'image':
            # 画像処理
            images_list = process_image(file_bytes, filename)
            total_pages = len(images_list)
            print(f"\n📊 画像を読み込みました")
            # 画像はテキスト抽出未対応（OCRが必要）
            pdf_texts = [""] * total_pages
        
        else:
            print(f"❌ 対応していないファイル形式: {file_type}")
            upload_progress["is_uploading"] = False
            return
        
        # 進捗情報を更新（総ページ数設定）
        upload_progress["total_pages"] = total_pages
        
        print(f"\n📊 総ページ数: {total_pages}")
        print("⌨️  キャンセルしたい場合: ターミナルで 'q' + Enter を入力\n")
        
        # ファイルメタデータ初期化
        if filename not in file_metadata:
            file_metadata[filename] = {"pages": [], "size": file_size, "upload_time": ""}
        
        file_metadata[filename]["upload_time"] = datetime.now().isoformat()
        file_metadata[filename]["size"] = file_size
        
        processed_pages = 0
        
        # 各ページ（スライド・画像）を処理
        for page_num, pil_image in enumerate(images_list):
            # キャンセルチェック
            if upload_cancel_flag:
                print("\n" + "="*60)
                print(f"⚠️  キャンセルが検出されました")
                print(f"📝 処理済み: {processed_pages}/{total_pages}ページ")
                print(f"💾 {processed_pages}ページを保存します...")
                print("="*60 + "\n")
                break
            
            # 進捗表示（10ページごとまたは最終ページ）
            if page_num % 10 == 0 or page_num == total_pages - 1:
                progress = (page_num + 1) / total_pages * 100
                print(f"  📄 処理中: {page_num + 1}/{total_pages} ページ ({progress:.1f}%)")
            
            # 進捗情報をリアルタイム更新
            upload_progress["current_page"] = page_num + 1
            upload_progress["percentage"] = int((page_num + 1) / total_pages * 100)
            
            # 画像をBase64エンコード（オリジナル）
            img_buffer = io.BytesIO()
            pil_image.save(img_buffer, format="PNG")
            img_bytes = img_buffer.getvalue()
            img_b64 = base64.b64encode(img_bytes).decode()
            
            # 🚀 VLM検索用画像を事前生成（検索時の高速化のため）
            img_b64_vlm = compress_image_for_vlm(img_b64)
            
            # ColPali埋め込みを生成（MPS対応）
            device = next(model.parameters()).device  # モデルのデバイスを取得
            batch_images = processor.process_images([pil_image]).to(device)
            with torch.no_grad():
                embeddings = model(**batch_images)
            
            page_data = {
                "page_num": page_num + 1,
                "filename": filename,
                "image_b64": img_b64,                      # ① 表示用（PDF原寸）
                "image_b64_vlm": img_b64_vlm,              # ② VLM検索用（1024px、品質90%）
                "embedding": embeddings[0].cpu(),
                "page_text": pdf_texts[page_num] if page_num < len(pdf_texts) else ""  # ③ PDFテキスト（ブースト用）
            }
            page_index.append(page_data)
            file_metadata[filename]["pages"].append(page_num + 1)
            processed_pages += 1
        
        # 🚀 最適化: ループ終了後に1回だけ保存（100ページで100倍高速化）
        try:
            with open("index_cache.pkl", "wb") as f:
                pickle.dump(page_index, f)
            with open("file_metadata.pkl", "wb") as f:
                pickle.dump(file_metadata, f)
            print(f"\n💾 インデックスとメタデータを自動保存しました")
        except Exception as e:
            print(f"\n⚠️  保存失敗: {e}")

        if upload_cancel_flag:
            print("\n" + "="*60)
            print(f"✅ キャンセル完了")
            print(f"📝 保存済み: {processed_pages}ページ")
            print(f"🔍 検索機能で利用可能です")
            print("="*60 + "\n")
            
            # フラグと進捗状態をリセット
            upload_cancel_flag = False
            upload_progress["is_uploading"] = False
            upload_progress["current_page"] = processed_pages
            upload_progress["percentage"] = int(processed_pages / total_pages * 100) if total_pages > 0 else 0
            return
        
        print("\n" + "="*60)
        print(f"✅ インデックス化完了: {filename}")
        print(f"📝 処理済み: {processed_pages}ページ")
        print("="*60 + "\n")
        
        # 進捗状態をリセット
        upload_progress["is_uploading"] = False
        upload_progress["current_page"] = processed_pages
        upload_progress["percentage"] = 100
        
    except Exception as e:
        print(f"❌ バックグラウンド処理エラー: {e}")
        import traceback
        traceback.print_exc()
        upload_progress["is_uploading"] = False



async def search_with_query_expansion(
    original_query: str,
    page_index: list,
    model,
    processor,
    llm_config: dict = None,
    query_embeddings_cache: dict = None
) -> tuple[list[float], list[str]]:
    """
    LLMベースのクエリ拡張を使ったColPali検索（汎用的・メンテナンスフリー）
    
    ルールベースの拡張を完全に廃止し、LLMに任せることで：
    - ドメイン知識不要
    - スケーラブル（新しいトピックに自動対応）
    - メンテナンス不要
    
    Args:
        original_query: 元のクエリ
        page_index: ページインデックス
        model: ColPaliモデル
        processor: プロセッサ
        llm_config: LLM設定（クエリ拡張用）
        query_embeddings_cache: クエリ埋め込みのキャッシュ（オプション）
    
    Returns:
        (統合後のスコアリスト, 拡張クエリリスト)
    """
    # 1. LLMでクエリ拡張（llm_configがあれば使用、なければ元のクエリのみ）
    if llm_config:
        expanded_queries = await expand_query_with_llm(original_query, llm_config)
    else:
        print(f"\n⚠️  LLM設定がないため、クエリ拡張をスキップします。")
        print(f"   元のクエリのみで検索します: {original_query}\n")
        expanded_queries = [original_query]
    
    print(f"\n{'='*60}")
    print(f"🔍 クエリ拡張による検索精度向上")
    print(f"{'='*60}")
    print(f"   元のクエリ: {original_query}")
    print(f"   拡張クエリ数: {len(expanded_queries)}個")
    for i, q in enumerate(expanded_queries, 1):
        print(f"   {i}. {q}")
    print(f"{'='*60}\n")
    
    # 2. 各拡張クエリでColPali検索
    all_scores = []
    device = next(model.parameters()).device
    all_embeddings = [item["embedding"] for item in page_index]
    
    for i, query in enumerate(expanded_queries):
        # クエリ埋め込み生成（キャッシュがあれば使用）
        if query_embeddings_cache and query in query_embeddings_cache:
            query_embeddings = query_embeddings_cache[query]
        else:
            batch_queries = processor.process_queries([query]).to(device)
            with torch.no_grad():
                query_embeddings = model(**batch_queries)
            
            if query_embeddings_cache is not None:
                query_embeddings_cache[query] = query_embeddings
        
        # スコア計算
        scores = processor.score_multi_vector(query_embeddings, all_embeddings)[0]
        all_scores.append(scores)
        
        print(f"   ✅ クエリ{i}/{len(expanded_queries)}の検索完了")
    
    # 3. スコアを統合（重み付け平均）
    # 元のクエリを最も重視（40%）、残りを均等配分
    if len(expanded_queries) > 1:
        weights = [0.4] + [0.6 / (len(expanded_queries) - 1)] * (len(expanded_queries) - 1)
    else:
        weights = [1.0]
    
    # NumPyの重み付け平均
    weighted_scores = np.average(all_scores, axis=0, weights=weights)
    final_scores = weighted_scores.tolist()
    
    # 🚀 スコアブースト機能: ページ内容に基づいて関連性の高いページをブースト
    # ドメイン特化のキーワードセットを使用（boost_keywords_config.jsonで設定）
    boost_keywords = boost_keywords_config.get("merged_keywords", [])
    boost_config = boost_keywords_config.get("boost_config", {})
    boost_per_keyword = boost_config.get("boost_per_keyword", 0.05)
    max_boost_multiplier = boost_config.get("max_boost_multiplier", 1.30)
    min_keyword_count_for_logging = boost_config.get("min_keyword_count_for_logging", 3)
    
    boosted_pages = []
    
    for i, page_info in enumerate(page_index):
        # ページのテキストコンテンツを取得
        # 優先順位: page_text（PDFテキスト） → ocr_text（OCR結果） → ファイル名
        page_text = page_info.get('page_text', '')
        
        if not page_text:
            page_text = page_info.get('ocr_text', '')
        
        if not page_text:
            page_text = f"{page_info.get('filename', '')} P.{page_info['page_num']}"
        
        # キーワードマッチング（すべてのページに公平に適用）
        matched_keywords = []
        keyword_counts = {}
        
        for kw in boost_keywords:
            if kw in page_text:
                count = page_text.count(kw)
                matched_keywords.append(kw)
                keyword_counts[kw] = count
        
        if matched_keywords:
            # マッチしたキーワード数に応じてブーストを適用
            boost_multiplier = min(1.0 + (len(matched_keywords) * boost_per_keyword), max_boost_multiplier)
            original_score = final_scores[i]
            final_scores[i] *= boost_multiplier
            
            # ログ記録（一定数以上のキーワードマッチがあった場合のみ）
            if len(matched_keywords) >= min_keyword_count_for_logging:
                boosted_pages.append({
                    'page_num': page_info['page_num'],
                    'filename': page_info.get('filename', '不明'),
                    'original_score': original_score,
                    'boosted_score': final_scores[i],
                    'boost_ratio': boost_multiplier,
                    'matched_keywords': matched_keywords,
                    'keyword_counts': keyword_counts,
                    'text_length': len(page_text)
                })
    
    if boosted_pages:
        print(f"\n🚀 スコアブースト適用:")
        print(f"   使用キーワード数: {len(boost_keywords)}個（設定ファイル: boost_keywords_config.json）")
        print(f"   ブースト適用ページ数: {len(boosted_pages)}ページ")
        for page_boost in sorted(boosted_pages, key=lambda x: x['boosted_score'], reverse=True)[:5]:
            # キーワードと出現回数を表示
            kw_display = ', '.join([f"{kw}({page_boost['keyword_counts'][kw]})回" for kw in page_boost['matched_keywords']])
            print(f"   P.{page_boost['page_num']:3} - 元: {page_boost['original_score']:5.2f} → ブースト後: {page_boost['boosted_score']:5.2f} "
                  f"(×{page_boost['boost_ratio']:.2f}) - マッチ: {kw_display} - テキスト長: {page_boost['text_length']}文字")
    
    # 4. スコア変化を分析（ブースト後の最終スコアを使用）
    print(f"\n📊 クエリ拡張 + ブーストによる最終スコア:")
    print(f"   統合方法: 重み付け平均（元クエリ{weights[0]*100:.0f}%、拡張各{weights[1]*100:.1f}%）+ キーワードブースト")
    print(f"\n   上位10ページの最終スコア:")
    
    original_scores = all_scores[0]  # 元のクエリのスコア
    top_10_indices = np.argsort(final_scores)[::-1][:10]
    
    for rank, idx in enumerate(top_10_indices, 1):
        page_num = page_index[idx]['page_num']
        filename = page_index[idx].get('filename', '不明')
        display_name = file_metadata.get(filename, {}).get('display_name', filename)
        original_score = original_scores[idx]
        final_score = final_scores[idx]
        change = final_score - original_score
        change_symbol = "↑" if change > 0 else "↓" if change < 0 else "="
        
        print(f"   {rank:2d}位: P.{page_num:3} - 元: {original_score:5.2f} → 統合: {final_score:5.2f} ({change:+.2f} {change_symbol}) - {display_name}")
    
    print(f"{'='*60}\n")
    
    return final_scores, expanded_queries


def save_search_history():
    """検索履歴をJSONファイルに保存"""
    global search_history
    try:
        with open("history_cache.json", "w", encoding="utf-8") as f:
            json.dump(search_history, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️  検索履歴の保存失敗: {e}")

@app.post("/search")
async def search_pages(req: SearchRequest):
    """クエリに基づいてページを検索し、複数ページを統合した1つの回答を生成"""
    print(f"\n{'='*60}")
    print(f"🔍 検索リクエスト受信（統合回答モード）")
    print(f"   クエリ: {req.query}")
    print(f"   ストリーミング: {req.use_streaming}")
    print(f"   統合スキップ: {req.skip_integration}")
    print(f"   LLM設定: {req.llm_config}")
    print(f"{'='*60}\n")
    
    # ストリーミングモードの場合は別の関数を呼ぶ
    if req.use_streaming:
        return StreamingResponse(
            search_pages_streaming(req),
            media_type="text/event-stream"
        )
    
    if not page_index:
        raise HTTPException(
            status_code=400,
            detail="先にPDFをアップロードしてください"
        )
    
    if demo_mode:
        # デモモード: 統合回答のダミーを返す
        return {
            "integrated_answer": f"【デモモード】\n\n「{req.query}」に関する情報は見つかりませんでした。実際の検索を行うには、ColPaliモデルをロードしてください。",
            "referenced_pages": [],
            "total_pages_analyzed": 0
        }
    
    # 🎯 LLMベースのクエリ拡張を使ったColPali検索
    colpali_scores, expanded_queries = await search_with_query_expansion(
        original_query=req.query,
        page_index=page_index,
        model=model,
        processor=processor,
        llm_config=req.llm_config  # LLM設定を渡す
    )
    
    # クエリ埋め込みも取得（ヒートマップ生成用）
    device = next(model.parameters()).device
    batch_queries = processor.process_queries([req.query]).to(device)
    with torch.no_grad():
        query_embeddings = model(**batch_queries)
    
    # 🎯 ColPaliスコア分析（デバッグ用）
    print(f"\n{'='*60}")
    print(f"📊 ColPaliスコア分析（クエリ拡張後）")
    print(f"{'='*60}")
    print(f"   総ページ数: {len(colpali_scores)}")
    print(f"   スコア範囲: {min(colpali_scores):.2f} - {max(colpali_scores):.2f}")
    print(f"   平均スコア: {np.mean(colpali_scores):.2f}")
    print(f"   中央値: {np.median(colpali_scores):.2f}")
    print(f"\n📈 上位10ページのスコア:")
    top_10_indices = np.argsort(colpali_scores)[::-1][:10]
    for rank, idx in enumerate(top_10_indices, 1):
        page = page_index[idx]
        score = colpali_scores[idx]
        filename = page.get('filename', '不明')
        page_num = page.get('page_num', '?')
        display_name = file_metadata.get(filename, {}).get('display_name', filename)
        print(f"   {rank:2d}位: P.{page_num:3} - スコア: {score:6.2f} - {display_name}")
    print(f"{'='*60}\n")
    
    # 🎯 ハイブリッドスコアリング実装
    print(f"\n{'='*60}")
    print(f"🔄 ハイブリッドスコアリング開始")
    print(f"{'='*60}\n")
    
    # LLM設定を詳細にログ出力
    print(f"📋 LLM設定の確認:")
    print(f"   req.llm_config: {req.llm_config}")
    print(f"   type: {type(req.llm_config)}")
    
    if req.llm_config and isinstance(req.llm_config, dict):
        print(f"   📊 LLM設定の詳細:")
        for key, value in req.llm_config.items():
            if key == 'api_key':
                print(f"      {key}: {value[:15] if value else 'なし'}...")
            else:
                print(f"      {key}: {value}")
    
    if req.llm_config:
        print(f"   キー一覧: {list(req.llm_config.keys()) if isinstance(req.llm_config, dict) else 'Not a dict'}")
        if isinstance(req.llm_config, dict):
            print(f"   provider: {req.llm_config.get('provider', 'なし')}")
            model_name_value = req.llm_config.get('model_name') or req.llm_config.get('model', 'なし')
            print(f"   model_name: {model_name_value}")
            api_key = req.llm_config.get('api_key', '')
            print(f"   api_key: {'あり (' + api_key[:10] + '...)' if api_key else 'なし'}")
    
    # LLMスコアリングを実行（LLM設定がある場合のみ）
    use_llm_scoring = bool(req.llm_config and req.llm_config.get("api_key"))
    
    print(f"\n🎯 use_llm_scoring = {use_llm_scoring} (type: {type(use_llm_scoring)})\n")
    
    if use_llm_scoring:
        print("✅ LLMスコアリングを使用します")
        
        # 🎯 候補ページ数の動的調整（改善版）
        max_score = max(colpali_scores)
        min_score = min(colpali_scores)
        score_range = max_score - min_score
        sorted_scores = sorted(colpali_scores, reverse=True)
        
        # 方法1: 閾値ベース（最高スコアの85%以上 - より厳しく）
        threshold_ratio = 0.85
        threshold = max_score * threshold_ratio
        threshold_candidates = [i for i, score in enumerate(colpali_scores) if score >= threshold]
        threshold_count = len(threshold_candidates)
        
        # 方法2: スコアの急降下を検出（エルボーポイント - 改善版）
        score_diffs = np.diff(sorted_scores)
        
        if len(score_diffs) > 0 and len(sorted_scores) > 1:
            # スコア差が小さい場合の特別処理
            if score_range < 5.0:  # スコア差が5点未満の場合
                # スコア差が小さい → 上位10-15ページを候補に
                elbow_count = min(12, len(sorted_scores))
                print(f"   💡 スコア差が小さい（{score_range:.2f}点）ため、上位{elbow_count}ページを候補化")
            else:
                # 通常のエルボーポイント検出
                avg_diff = np.mean(np.abs(score_diffs))
                std_diff = np.std(np.abs(score_diffs))
                threshold_diff = avg_diff + std_diff * 0.5  # 平均 + 0.5標準偏差
                
                elbow_candidates = []
                for i, diff in enumerate(score_diffs):
                    if abs(diff) < threshold_diff:  # 緩やかな下降
                        elbow_candidates.append(i)
                    else:  # 急降下
                        break
                elbow_count = min(len(elbow_candidates) + 1, 15)  # 最大15ページ
        else:
            elbow_count = 6
        
        # 🎯 候補ページ数を固定5ページに設定（動的調整を無効化）
        candidate_count = 5  # 目標: 候補5ページで関連資料を網羅
        
        print(f"\n🎯 候補ページ数: 固定5ページ（動的調整無効）")
        print(f"   スコア範囲: {min_score:.2f} - {max_score:.2f} (差: {score_range:.2f})")
        print(f"   📊 最終決定: {candidate_count}ページ（固定値）\n")
        
        candidate_indices = np.argsort(colpali_scores)[::-1][:candidate_count]
        
        print(f"   🚀 候補ページ数: {candidate_count}ページ")
        
        # 🚀 高速化: LLMスコアを並列計算（セマフォなし - 完全並列実行）
        async def rate_limited_llm_score(idx):
            """並列LLMスコアリング"""
            page_num = page_index[idx]['page_num']
            start_timestamp = time.strftime("%H:%M:%S", time.localtime())
            print(f"   🚀 [{start_timestamp}] P.{page_num} - 並列処理開始")
            
            result = await generate_llm_relevance_score_with_cache(
                req.query,
                page_index[idx],
                req.llm_config
            )
            
            complete_timestamp = time.strftime("%H:%M:%S", time.localtime())
            print(f"   ✅ [{complete_timestamp}] P.{page_num} - 並列処理完了")
            
            return result
        
        parallel_start_timestamp = time.strftime("%H:%M:%S", time.localtime())
        print(f"\n{'='*60}")
        print(f"   🚀 [{parallel_start_timestamp}] 完全並列実行開始（制限なし）")
        print(f"   📊 候補ページ: {[page_index[idx]['page_num'] for idx in candidate_indices]}")
        print(f"   💡 {candidate_count}つのタスクが同時実行されます")
        print(f"{'='*60}\n")
        parallel_start_time = time.time()
        
        # 明示的にコルーチンのリストを作成（重要：ループで作成）
        print(f"   📝 コルーチンオブジェクトを事前作成...\n")
        coroutines = []
        for idx in candidate_indices:
            coro = rate_limited_llm_score(idx)
            coroutines.append(coro)
            print(f"   ✅ P.{page_index[idx]['page_num']}のコルーチン作成完了")
        
        print(f"\n   🚀 asyncio.gather()で{len(coroutines)}個のタスクを並列実行...\n")
        llm_scores_list = await asyncio.gather(*coroutines, return_exceptions=True)
        
        elapsed = time.time() - parallel_start_time
        parallel_end_timestamp = time.strftime("%H:%M:%S", time.localtime())
        print(f"\n{'='*60}")
        print(f"   ⚡ [{parallel_end_timestamp}] 並列実行完了: {elapsed:.2f}秒")
        print(f"{'='*60}\n")
        
        # 結果を辞書に変換（エラー処理含む）
        pages_with_answer = []  # 回答ありと判定されたページのリスト
        for idx, result in zip(candidate_indices, llm_scores_list):
            if isinstance(result, Exception):
                print(f"   ⚠️ ページ{idx}でエラー: {result}")
                print(f"   エラータイプ: {type(result).__name__}")
                import traceback
                traceback.print_exception(type(result), result, result.__traceback__)
                # エラー時は回答なしとみなす
            else:
                # YES/NO判定のみ（スコアなし）
                has_answer = result
                if has_answer:
                    pages_with_answer.append(idx)
                    print(f"   ✅ ページ{idx}: 回答あり")
                else:
                    print(f"   ❌ ページ{idx}: 回答なし")
        
        # 回答ありのページがない場合
        if not pages_with_answer:
            print(f"\n⚠️ 回答ありのページが見つかりませんでした")
            # 空の結果を返す
            return {
                "integrated_answer": "申し訳ございません。質問に対する回答が含まれるページが見つかりませんでした。",
                "referenced_pages": [],
                "total_pages_analyzed": candidate_count
            }
        
        # 回答ありのページをColPaliスコア順にソート
        pages_with_answer_sorted = sorted(pages_with_answer, key=lambda idx: colpali_scores[idx], reverse=True)
        
        print(f"\n📊 VLM判定結果:")
        print(f"   総候補数: {len(candidate_indices)}ページ")
        print(f"   回答あり: {len(pages_with_answer)}ページ")
        print(f"   回答なし: {len(candidate_indices) - len(pages_with_answer)}ページ")
        
        
        print(f"\n   ✅ 回答を含むページ数: {len(pages_with_answer_sorted)}")
        
        # 参照ページ情報を構築（JSON変換安全化）
        referenced_pages = []
        for idx in pages_with_answer_sorted:
            filename = page_index[idx]["filename"]
            display_name = file_metadata.get(filename, {}).get("display_name", filename)
            
            # ColPaliスコアをスケーリング（表示用）
            colpali_scaled = colpali_scores[idx] * 100
            
            referenced_pages.append({
                "page_num": int(page_index[idx]["page_num"]) if isinstance(page_index[idx]["page_num"], (np.integer, np.int64)) else page_index[idx]["page_num"],
                "filename": page_index[idx]["filename"],
                "display_name": display_name,
                "score": float(colpali_scaled),  # ColPaliスコアのみ
                "colpali_score": float(colpali_scaled),
                "llm_score": 0.0,
                "image_b64": page_index[idx]["image_b64"]
            })
        
        # JSON変換を安全に実行
        referenced_pages = convert_to_json_serializable(referenced_pages)
        
        # 🚀 高速化オプション: 統合回答スキップ（参照ページのみ表示）
        if req.skip_integration:
            print(f"\n⚡ 統合回答スキップモード（参照ページのみ表示）\n")
            return {
                "integrated_answer": "",  # 空文字列
                "referenced_pages": referenced_pages,
                "total_pages_analyzed": candidate_count,
                "skipped": True
            }
        
        # 🎯 複数ページを統合した回答を生成
        page_contents_for_answer = []
        for idx in pages_with_answer_sorted:
            page_contents_for_answer.append({
                "idx": idx,
                "filename": page_index[idx]["filename"],
                "page_num": page_index[idx]["page_num"],
                "image_b64": page_index[idx]["image_b64"]
            })
        
        integrated_answer = await generate_integrated_answer(
            req.query,
            page_contents_for_answer,
            page_index,
            req.llm_config
        )
        
        print(f"\n✅ 統合回答生成完了\n")
        
        return {
            "integrated_answer": integrated_answer,
            "referenced_pages": referenced_pages,
            "total_pages_analyzed": candidate_count
        }
        
    else:
        # LLM設定がない場合はエラー
        raise HTTPException(
            status_code=400,
            detail="統合回答生成にはLLMモデルの選択が必須です。設定ページでLLMモデルを登録してください。"
        )

def generate_attention_heatmap(query: str, page_data: dict, query_embedding: torch.Tensor = None) -> str:
    """
    ColPaliの公式スコアリングに基づいてヒートマップを生成
    
    ColPaliのスコアは「各クエリトークンが最も類似する画像パッチを見つけ、その類似度を合計したもの」
    ヒートマップでは「各パッチが何回選ばれたか & その類似度」を可視化する
    
    Args:
        query: 検索クエリ
        page_data: ページデータ（画像とembedding含む）
        query_embedding: クエリの埋め込みベクトル（オプション）
    
    Returns:
        Base64エンコードされたヒートマップ画像
    """
    try:
        print(f"🔥 ヒートマップ生成開始: P.{page_data['page_num']}")
        
        # クエリ埋め込みが渡されていない場合は生成（MPS対応）
        if query_embedding is None:
            device = next(model.parameters()).device  # モデルのデバイスを取得
            batch_queries = processor.process_queries([query]).to(device)
            with torch.no_grad():
                query_embedding = model(**batch_queries)
        
        # ページの埋め込みを取得
        page_embedding = page_data["embedding"]
        
        # ColPaliの公式スコアリング方法に従う
        # query_embedding: [1, num_query_tokens, dim]
        # page_embedding: [num_image_patches, dim]
        
        query_vecs = query_embedding[0]  # [num_query_tokens, dim]
        page_vecs = page_embedding  # [num_patches, dim]
        
        # 🔥 重要：ColPaliのスコアリング方法
        # 1. 各クエリトークンについて、全パッチとの類似度を計算
        # 2. 各クエリトークンは最も類似するパッチを選ぶ（MaxSim）
        # 3. 全クエリトークンの類似度を合計 = 最終スコア
        
        # 類似度行列を計算: [num_query_tokens, num_patches]
        similarity_matrix = torch.matmul(query_vecs, page_vecs.T)
        
        print(f"   📊 クエリトークン数: {similarity_matrix.shape[0]}, パッチ数: {similarity_matrix.shape[1]}")
        
        # 🔥 各パッチの重要度を計算
        # 方法1: 各クエリトークンがそのパッチを選んだ回数と類似度を集計
        # 方法2: そのパッチが最大類似度として選ばれた回数を重みとして加算
        
        num_patches = similarity_matrix.shape[1]
        patch_importance = torch.zeros(num_patches)
        
        # 🔍 詳細分析用：各パッチが何回選ばれたかをカウント
        patch_selection_count = torch.zeros(num_patches)
        
        # 各クエリトークンについて
        for query_idx in range(similarity_matrix.shape[0]):
            # このクエリトークンの全パッチとの類似度
            token_similarities = similarity_matrix[query_idx]  # [num_patches]
            
            # 最大類似度を持つパッチを見つける
            max_patch_idx = torch.argmax(token_similarities).item()
            max_similarity = token_similarities[max_patch_idx].item()
            
            # そのパッチの重要度に加算（ColPaliのスコアに寄与した量）
            patch_importance[max_patch_idx] += max_similarity
            
            # 選択回数をカウント
            patch_selection_count[max_patch_idx] += 1
        
        patch_scores_np = patch_importance.cpu().numpy()
        patch_count_np = patch_selection_count.cpu().numpy()
        
        # 総スコアを計算（デバッグ用）
        total_score = patch_scores_np.sum()
        print(f"   🎯 総スコア: {total_score:.2f} (これが検索結果のスコアと一致するはず)")
        print(f"   📈 パッチ重要度範囲: {patch_scores_np.min():.3f} - {patch_scores_np.max():.3f}")
        
        # 🔍 クエリトークン分析
        num_query_tokens = similarity_matrix.shape[0]
        print(f"   🔤 クエリ「{query}」は {num_query_tokens} 個のトークンに分割されました")
        
        # 🔥 重要：スコアが0のパッチ（選ばれなかったパッチ）の数を確認
        zero_patches = np.sum(patch_scores_np == 0)
        nonzero_patches = np.sum(patch_scores_np > 0)
        print(f"   ℹ️  選ばれたパッチ: {nonzero_patches}, 選ばれなかったパッチ: {zero_patches}")
        
        # 🔥 デバッグ：スコアの分布を確認
        if nonzero_patches > 0:
            nonzero_values = patch_scores_np[patch_scores_np > 0]
            print(f"   📊 非ゼロスコアの統計:")
            print(f"      - 最小値: {nonzero_values.min():.3f}")
            print(f"      - 最大値: {nonzero_values.max():.3f}")
            print(f"      - 平均値: {nonzero_values.mean():.3f}")
            print(f"      - 中央値: {np.median(nonzero_values):.3f}")
            print(f"      - 90パーセンタイル: {np.percentile(nonzero_values, 90):.3f}")
            print(f"      - 95パーセンタイル: {np.percentile(nonzero_values, 95):.3f}")
            
            # 🔍 スコア分析：上位10個のパッチを詳細表示
            top_k_analysis = 10
            top_indices = np.argsort(patch_scores_np)[::-1][:top_k_analysis]
            print(f"\n   🔬 スコア分析：上位{top_k_analysis}個のパッチ")
            print(f"   {'順位':<4} {'パッチID':<8} {'スコア':<10} {'選択回数':<8} {'累積%':<10} {'グリッド位置'}")
            print(f"   {'-'*70}")
            
            cumulative_score = 0
            for rank, idx in enumerate(top_indices, 1):
                score = patch_scores_np[idx]
                count = int(patch_count_np[idx])
                cumulative_score += score
                cumulative_percent = (cumulative_score / total_score) * 100
                
                # グリッド位置を計算（32x32グリッドと仮定）
                grid_size = int(np.sqrt(len(patch_scores_np)))
                row = idx // grid_size
                col = idx % grid_size
                
                print(f"   {rank:<4} #{idx:<7} {score:<10.3f} {count:<8} {cumulative_percent:<10.1f}% ({row},{col})")
            
            print(f"\n   💡 上位10個のパッチで総スコアの{cumulative_percent:.1f}%を占めています")
            print(f"   💡 選択回数 = そのパッチが何個のクエリトークンに選ばれたか")
            print(f"   💡 グリッド位置: (行, 列) ※ 左上が(0,0)、右下が({grid_size-1},{grid_size-1})")
            print(f"   💡 グリッドサイズ: {grid_size}x{grid_size} = {grid_size*grid_size}パッチ")
            print()
        
        # 🔥 スポットライト方式：上位5%のパッチのみ表示
        # これにより、本当に重要な領域だけが光る
        
        # ステップ1: 上位5%の閾値を計算
        if nonzero_patches > 0:
            threshold_percentile = 95  # 上位5%（より厳しく）
            threshold_value = np.percentile(patch_scores_np[patch_scores_np > 0], threshold_percentile)
            print(f"   🎯 上位5%の閾値: {threshold_value:.3f}")
            
            # ステップ2: 閾値以下を完全にゼロにする
            patch_scores_filtered = patch_scores_np.copy()
            patch_scores_filtered[patch_scores_np < threshold_value] = 0
            
            # フィルタ後の統計
            filtered_nonzero = np.sum(patch_scores_filtered > 0)
            print(f"   ✂️  スポットライト対象パッチ: {filtered_nonzero} (元: {nonzero_patches})")
        else:
            patch_scores_filtered = patch_scores_np.copy()
        
        # スコアを正規化（0-1範囲）
        max_score = patch_scores_filtered.max()
        if max_score > 0:
            patch_scores_normalized = patch_scores_filtered / max_score
        else:
            patch_scores_normalized = np.zeros_like(patch_scores_filtered)
        
        print(f"   📊 正規化後のスコア範囲: {patch_scores_normalized.min():.3f} - {patch_scores_normalized.max():.3f}")
        print(f"   📊 スポットライト数: {np.sum(patch_scores_normalized > 0)}")
        
        # ガンマ補正は使わない（スポットライト方式では不要）
        patch_scores_spotlight = patch_scores_normalized
        
        print(f"   🔦 スポットライト強度範囲: {patch_scores_spotlight.min():.3f} - {patch_scores_spotlight.max():.3f}")
        
        # パッチをグリッドに変換（ColPaliは通常 32x32 = 1024 パッチ）
        num_patches = len(patch_scores_spotlight)
        grid_size = int(np.sqrt(num_patches))
        
        # 完全な正方形でない場合は調整
        if grid_size * grid_size != num_patches:
            grid_size = int(np.ceil(np.sqrt(num_patches)))
            padded_scores = np.zeros(grid_size * grid_size)
            padded_scores[:num_patches] = patch_scores_spotlight
            patch_scores_spotlight = padded_scores
        
        heatmap_grid = patch_scores_spotlight.reshape(grid_size, grid_size)
        
        print(f"   🔲 グリッドサイズ: {grid_size}x{grid_size}")
        
        # 元の画像をデコード
        image_bytes = base64.b64decode(page_data["image_b64"])
        original_image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        original_width, original_height = original_image.size
        
        # 🔦 スポットライト用のマスクを作成
        # ガウシアンブラーを適用してソフトなスポットライト効果
        from scipy.ndimage import gaussian_filter
        
        # ヒートマップを元画像サイズにリサイズ
        heatmap_resized = np.array(Image.fromarray((heatmap_grid * 255).astype(np.uint8)).resize(
            (original_width, original_height), Image.BILINEAR
        )) / 255.0
        
        # ガウシアンブラーを適用（スポットライト効果）
        spotlight_sigma = min(original_width, original_height) / 50  # 画像サイズに応じて調整
        heatmap_blurred = gaussian_filter(heatmap_resized, sigma=spotlight_sigma)
        
        # ブラー後の正規化
        if heatmap_blurred.max() > 0:
            heatmap_blurred = heatmap_blurred / heatmap_blurred.max()
        
        print(f"   🌟 ガウシアンブラー適用: sigma={spotlight_sigma:.1f}")
        print(f"   📊 ブラー後のスコア範囲: {heatmap_blurred.min():.3f} - {heatmap_blurred.max():.3f}")
        
        # 🔦 スポットライトカラーマップ（明るく鮮やかに）
        # スコア0: 完全に透明（元画像そのまま）
        # スコア0.5-0.7: 黄色～オレンジ（注目領域）
        # スコア0.7-1.0: 赤～白（最重要領域）
        colors_spotlight = [
            (0.0, '#000000'),    # 黒（透明）
            (0.3, '#ffff00'),    # 黄色（スポットライト開始）
            (0.5, '#ffaa00'),    # オレンジ
            (0.7, '#ff5500'),    # 赤オレンジ
            (0.85, '#ff0000'),   # 赤
            (1.0, '#ffffff')     # 白（最も重要）
        ]
        
        # カラーマップを作成
        from matplotlib.colors import LinearSegmentedColormap
        cmap = LinearSegmentedColormap.from_list(
            'spotlight',
            [c[1] for c in colors_spotlight],
            N=256
        )
        
        # ヒートマップを適用（ブラー後のデータを使用）
        heatmap_colored = cmap(heatmap_blurred)[:, :, :3]  # RGB部分のみ
        heatmap_colored = (heatmap_colored * 255).astype(np.uint8)
        
        # 🔦 スポットライトブレンディング（視認性改善版）
        # 元画像を50%に暗くして、スポットライトを明るく強調
        
        original_array = np.array(original_image).astype(np.float32)
        spotlight_array = heatmap_colored.astype(np.float32)
        
        # アルファチャンネル：スポットライトの強度
        alpha_channel = heatmap_blurred
        
        print(f"   🔦 スポットライト統計:")
        print(f"      - 最小値: {alpha_channel.min():.3f}")
        print(f"      - 最大値: {alpha_channel.max():.3f}")
        print(f"      - 平均値: {alpha_channel.mean():.3f}")
        print(f"      - >0.1の割合: {(alpha_channel > 0.1).sum() / alpha_channel.size * 100:.1f}%")
        
        # 🔥 視認性改善：元画像を暗くする
        original_dimmed = original_array * 0.5  # 50%に暗く
        
        # 🔦 加算合成：スポットライトを元画像に加算（強度1.5倍）
        blended_array = original_dimmed.copy()
        
        for c in range(3):  # RGB各チャンネル
            # スポットライトを加算（150%の強度でより明るく）
            blended_array[:, :, c] = original_dimmed[:, :, c] + spotlight_array[:, :, c] * alpha_channel * 1.5
        
        # 255を超えた値はクリップ
        blended_array = np.clip(blended_array, 0, 255)
        
        print(f"   ✨ 視認性改善: 元画像50%減光 + スポットライト150%強度")
        
        blended = Image.fromarray(blended_array.astype(np.uint8))
        
        # Base64エンコード
        buffer = io.BytesIO()
        blended.save(buffer, format="PNG")
        heatmap_b64 = base64.b64encode(buffer.getvalue()).decode()
        
        print(f"   ✅ ヒートマップ生成完了")
        return heatmap_b64
        
    except Exception as e:
        print(f"   ❌ ヒートマップ生成エラー: {e}")
        import traceback
        traceback.print_exc()
        # エラー時は空文字列を返す
        return ""

async def generate_llm_relevance_score_with_cache(query: str, page_data: dict, llm_config: dict = None) -> bool:
    """
    🚀 VLM判定（YES/NO判定のみ）
    
    Args:
        query: 検索クエリ
        page_data: ページデータ
        llm_config: LLM設定
    
    Returns:
        bool: 回答の有無（True = YES、False = NO）
    """
    # キャッシュ廃止 → 毎回独立した推論を実行（モデル間の公平な比較のため）
    print(f"   🔄 新規VLM判定実行（キャッシュなし）: P.{page_data.get('page_num', '?')}")
    
    # YES/NOのみboolを返す
    has_answer = await generate_llm_relevance_score(query, page_data, llm_config)
    return has_answer

async def generate_llm_relevance_score(query: str, page_data: dict, llm_config: dict = None) -> bool:
    """
    VLMを使用して、ページが質問に対する回答を含むかどうかを判定
    
    Args:
        query: 検索クエリ
        page_data: ページデータ
        llm_config: LLM設定
    
    Returns:
        bool: 回答の有無（True = YES、False = NO）
    """
    page_num = page_data.get('page_num', '?')
    
    try:
        # 詳細なデバッグログ（タイムスタンプ付き）
        start_time = time.time()
        timestamp = time.strftime("%H:%M:%S", time.localtime(start_time))
        print(f"\n{'='*60}")
        print(f"🤖 [{timestamp}] VLM判定開始: P.{page_num}")
        print(f"{'='*60}")
        print(f"   llm_config: {llm_config}")
        print(f"   llm_config type: {type(llm_config)}")
        
        if not llm_config:
            print(f"   ❌ LLM設定がNoneのため、判定不可")
            return False
        
        if "provider" not in llm_config:
            print(f"   ❌ providerキーがないため、判定不可")
            print(f"   利用可能なキー: {list(llm_config.keys())}")
            return False
        
        provider = llm_config.get("provider")
        model_name = llm_config.get("model_name") or llm_config.get("model", "")  # model_nameを優先、なければmodelを使用
        api_key = llm_config.get("api_key", "")
        
        print(f"   プロバイダー: {provider}")
        print(f"   モデル名: '{model_name}' (長さ: {len(model_name) if model_name else 0})")
        print(f"   APIキー: {'あり (' + api_key[:10] + '...)' if api_key else 'なし'}")
        
        if not model_name:
            print(f"   ❌ モデル名が設定されていません")
            print(f"   llm_config の内容: {llm_config}")
            return False
        
        if not api_key:
            print(f"   ❌ APIキーがないため、判定不可")
            return False
        
        print(f"   ✅ 設定OK、LLMスコアリング実行開始...")
        
        # 🚀 プロンプト構築（シビアなスコアリング + 詳細回答を同時取得）
        filename = page_data.get("filename", "不明")
        page_num = page_data.get("page_num", "?")
        display_name = file_metadata.get(filename, {}).get("display_name", filename)
        
        # プロンプト（完全日本語、判定基準明確化）
        scoring_prompt = f"""質問: {query}

この画像を見て、上記の質問に対して**具体的な答え**を導き出せますか？

【判定基準】
- YES: 画像の内容（文字、図表、矢印、構造、レイアウトなど）から質問への回答が明確に導き出せる
- NO: 関連情報はあるが、質問への具体的な答えは画像から読み取れない

【対応する質問タイプ】
✅ 数値・金額・日付（例：「売上高は？」「いつ開催？」）
✅ 図表の構造（例：「矢印の向きは？」「フローは循環型？」）
✅ 記載の有無（例：「〇〇について書かれている？」）
✅ 比較・関係性（例：「AとBの関係は？」）

**必ずYESまたはNOのみで答えてください**（他の文字は一切不要）。

回答:"""

        # 🚀 VLM検索用画像を使用（中画質: 1024px、品質88%）
        image_b64_vlm = page_data.get("image_b64_vlm")
        image_b64_original = page_data.get("image_b64", "")
        
        if image_b64_vlm:
            # VLM検索用画像を使用（推奨）
            image_b64 = image_b64_vlm
            print(f"   ✅ VLM検索用画像を使用: {len(image_b64)} bytes（1024px、品質90%）")
        else:
            # フォールバック: VLM画像がない場合は元画像を使用
            image_b64 = image_b64_original
            if image_b64:
                print(f"   ⚠️ VLM画像なし、元画像を使用: {len(image_b64)} bytes")
                print(f"   💡 ヒント: 最適なパフォーマンスのため、ファイルを再アップロードしてください")
            else:
                print(f"   ❌ 画像データが完全に欠落しています")
        
        if not image_b64:
            print(f"   ❌ 画像データがないため、判定不可")
            return False
        
        print(f"   📏 最終的な画像データ長: {len(image_b64)} bytes")
        
        score_text = ""
        
        # プロバイダーごとに処理
        if provider == "ollama":
            request_start = time.time()
            request_timestamp = time.strftime("%H:%M:%S", time.localtime(request_start))
            print(f"   📡 [{request_timestamp}] Ollama (ローカルVLM) に送信中... (aiohttp使用)")
            
            # Ollama APIのエンドポイント（デフォルト）
            ollama_url = "http://localhost:11434/api/generate"
            
            # モデル名（デフォルト: qwen2.5-vl:7b）
            ollama_model = model_name or "qwen2.5-vl:7b"
            print(f"   🤖 使用モデル: {ollama_model}")
            
            # Ollamaリクエスト（YES/NO判定のみ）
            payload = {
                "model": ollama_model,
                "prompt": scoring_prompt,
                "images": [image_b64],
                "stream": False,
                "keep_alive": -1,  # 🚀 追加: モデルを常にメモリに保持（再起動時も高速化）
                "options": {
                    "num_predict": 3,  # YES/NOは1トークンなので3で確実
                    "temperature": 0.0,  # 決定的な判定
                    "top_p": 0.05,  # 選択肢を極力絞る
                    "repeat_penalty": 1.0  # ペナルティなし
                }
            }
            
            # デバッグログ
            print(f"   📤 リクエスト: モデル={payload['model']}, 画像サイズ={len(payload['images'][0])} bytes, 設定={payload['options']}")
            
            try:
                # 非同期HTTPリクエスト（タイムアウト200秒）
                timeout = aiohttp.ClientTimeout(total=200)  # ⚡ 結果取得を優先
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(ollama_url, json=payload) as response:
                        response.raise_for_status()
                        result = await response.json()
                        score_text = result.get("response", "").strip()
                        
                        response_elapsed = time.time() - request_start
                        response_timestamp = time.strftime("%H:%M:%S", time.localtime())
                        print(f"   📥 [{response_timestamp}] Ollama応答受信 ({response_elapsed:.2f}秒)")
                        print(f"   📄 応答全文: {score_text}")
                        print(f"   📊 応答長: {len(score_text)} 文字")
                        print(f"   🔍 応答の最初の200文字: {score_text[:200]}")
            except aiohttp.ClientConnectionError:
                raise Exception("Ollamaサーバーに接続できません。Ollamaが起動しているか確認してください（http://localhost:11434）")
            except asyncio.TimeoutError:
                raise Exception("Ollama APIがタイムアウトしました（60秒）。軽量モデル（qwen2.5vl:3b-q4_K_M）の使用を推奨します。")
            except Exception as e:
                raise Exception(f"Ollama API エラー: {str(e)}")
        
        elif provider == "gemini":
            print(f"   📡 Gemini APIに送信中...")
            
            # 🚀 並列処理対応: 各リクエストごとに独立したインスタンスを作成
            def _call_gemini_sync():
                """同期的なGemini API呼び出し（スレッドプールで実行）"""
                import google.generativeai as genai
                from io import BytesIO
                
                # 各スレッドで独立した設定を行う
                genai.configure(api_key=api_key)
                
                # 画像をPIL Imageに変換
                image_bytes = base64.b64decode(image_b64)
                pil_image = Image.open(BytesIO(image_bytes))
                
                # モデル選択
                if not model_name:
                    raise Exception("モデル名が設定されていません。設定ページでモデルを登録してください。")
                
                selected_model = model_name
                print(f"   🤖 [Thread-{page_num}] 使用モデル: {selected_model}")
                
                # Geminiモデルを使用
                model = genai.GenerativeModel(selected_model)
                response = model.generate_content([scoring_prompt, pil_image])
                return response.text.strip()
            
            # 🚀 別スレッドで実行（真の並列処理）
            try:
                score_text = await asyncio.to_thread(_call_gemini_sync)
                print(f"   📥 Gemini応答: {score_text}")
            except Exception as model_error:
                print(f"   ❌ モデル '{model_name}' でエラー: {model_error}")
                print(f"   エラータイプ: {type(model_error).__name__}")
                
                # クォータエラーの場合は分かりやすいメッセージを表示
                error_message = str(model_error)
                if "ResourceExhausted" in str(type(model_error).__name__) or "429" in error_message or "quota" in error_message.lower():
                    print(f"\n   ⚠️ Gemini API クォータ超過")
                    print(f"   💡 無料枠の制限に達しました（20リクエスト/日）")
                    print(f"   💡 解決策:")
                    print(f"      1. 約1分待ってから再試行")
                    print(f"      2. または翌日まで待つ")
                    print(f"      3. または有料プランにアップグレード")
                    raise Exception(f"Gemini API クォータ超過: 1日の無料枠（20リクエスト）を使い切りました。しばらく待ってから再試行してください。")
                
                # その他のエラーの場合
                raise Exception(f"Geminiモデル '{model_name}' でエラーが発生しました: {str(model_error)[:200]}")
            
        elif provider == "openai":
            print(f"   📡 OpenAI APIに送信中...")
            if not model_name:
                raise Exception("OpenAIモデル名が設定されていません。")
            
            import openai
            client = openai.OpenAI(api_key=api_key)
            
            print(f"   🤖 使用モデル: {model_name}")
            response = client.chat.completions.create(
                model=model_name,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": scoring_prompt},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/png;base64,{image_b64}"
                                }
                            }
                        ]
                    }
                ],
                max_tokens=1000  # 詳細回答用に十分なトークン数を確保
            )
            score_text = response.choices[0].message.content.strip()
            print(f"   📥 OpenAI応答: {score_text}")
            
        elif provider == "anthropic":
            print(f"   📡 Claude APIに送信中...")
            if not model_name:
                raise Exception("Claudeモデル名が設定されていません。")
            
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            
            print(f"   🤖 使用モデル: {model_name}")
            message = client.messages.create(
                model=model_name,
                max_tokens=1000,  # 詳細回答用に十分なトークン数を確保
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/png",
                                    "data": image_b64
                                }
                            },
                            {
                                "type": "text",
                                "text": scoring_prompt
                            }
                        ]
                    }
                ]
            )
            score_text = message.content[0].text.strip()
            print(f"   📥 Claude応答: {score_text}")
        else:
            print(f"   ❌ 未対応のプロバイダー: {provider}")
            return False
        
        # 🚀 YES/NO判定を抽出（より厳格な判定）
        import re
        
        # 全角・半角空白、改行、特殊文字を削除し、大文字化
        cleaned_text = re.sub(r'[\s\u3000\n\r\t]+', '', score_text).upper()
        
        print(f"   🔍 クリーンアップ後: '{cleaned_text}'")
        print(f"   🔍 16進数ダンプ: {score_text.encode('utf-8').hex()[:200]}")
        
        # より厳格な判定（先頭3文字でYES/NOを検出）
        first_word = cleaned_text[:3]
        
        if first_word == 'YES':
            has_answer = True
            print(f"   ✅ 判定: YES (回答あり)")
        elif first_word in ['NO', 'N0']:  # 0 (ゼロ) もNOとして扱う
            has_answer = False
            print(f"   ❌ 判定: NO (回答なし)")
        elif 'YES' in cleaned_text and 'NO' not in cleaned_text:
            # YESのみ含まれる場合
            has_answer = True
            print(f"   ✅ 判定: YES (回答あり・後方検出)")
        elif 'NO' in cleaned_text and 'YES' not in cleaned_text:
            # NOのみ含まれる場合
            has_answer = False
            print(f"   ❌ 判定: NO (回答なし・後方検出)")
        else:
            # どちらも含まれていない、または両方含まれる場合はNO
            has_answer = False
            print(f"   ⚠️ 判定不明（デフォルト: NO）: 応答全文='{score_text[:100]}'")
        
        # 処理時間を計算
        end_time = time.time()
        elapsed = end_time - start_time
        end_timestamp = time.strftime("%H:%M:%S", time.localtime(end_time))
        print(f"   ⏱️ 処理時間: {elapsed:.2f}秒")
        print(f"{'='*60}")
        print(f"✅ [{end_timestamp}] VLM判定完了: P.{page_num} (回答{'あり' if has_answer else 'なし'})")
        print(f"{'='*60}\n")
        return has_answer
            
    except Exception as e:
        print(f"   ❌ VLM判定エラー (P.{page_num}): {e}")
        print(f"   エラータイプ: {type(e).__name__}")
        import traceback
        print(f"   スタックトレース:")
        traceback.print_exc()
        print(f"{'='*60}\n")
        return False

def _create_integration_prompt(query: str, page_contents: list) -> str:
    """
    🎯 統合回答生成用のプロンプトを作成（共通関数）
    
    Args:
        query: ユーザーの質問
        page_contents: ページ情報のリスト（各要素は {"filename": str, "page_num": int} を含む）
    
    Returns:
        統合回答生成用のプロンプト
    """
    # 参照元リストを生成
    source_list = "\n".join([f"   - {page['filename']} P.{page['page_num']}" for page in page_contents])
    
    prompt = f"""# 役割
あなたは社内資料に基づき、正確かつ誠実に回答する専門アシスタントです。
複数の資料から抽出されたコンテキスト（画像・テキスト情報）を統合し、ユーザーの質問に答えてください。

# 基本原則
1. **根拠に基づく回答**: 提供された資料の内容のみに基づいて回答してください。資料にない情報は「不明」と回答し、推測や外部知識での補完は厳禁です。
2. **情報の統合**: 複数の資料にまたがる情報は、矛盾がないよう整理して要約してください。
3. **出典の明記**: 回答の根拠となった資料名やページ番号（特定可能な場合）を文末または該当箇所に付記してください。
4. **簡潔さ**: ビジネス文書として、簡潔で分かりやすい日本語（敬体）で構成してください。

# 構成案
- 結論（質問に対する直接的な回答）
- 詳細説明（資料に基づく補足情報）
- 参照元（資料名リスト）

# 質問
{query}

# 参照可能な資料
{source_list}

# 指示
上記の{len(page_contents)}枚の画像を読み取り、質問に対する回答を生成してください。
回答は完全な文章で、途中で切らずに最後まで書いてください。"""
    
    return prompt

async def generate_integrated_answer(query: str, page_contents_for_answer: list, page_index: list, llm_config: dict) -> str:
    """
    🎯 複数ページを統合した最終回答を生成
    
    Args:
        query: ユーザーの質問
        page_contents_for_answer: 回答生成用のページ情報リスト（各要素は {"idx": int, "filename": str, "page_num": int, "image_b64": str}）
        page_index: 全ページのインデックス
        llm_config: LLM設定
    
    Returns:
        統合された最終回答
    """
    print(f"\n{'='*60}")
    print(f"🎯 統合回答生成開始")
    print(f"   質問: {query}")
    print(f"   参照ページ数: {len(page_contents_for_answer)}")
    print(f"{'='*60}\n")
    
    try:
        provider = llm_config.get("provider")
        model_name = llm_config.get("model_name") or llm_config.get("model", "")
        api_key = llm_config.get("api_key", "")
        
        if not api_key:
            return "エラー: APIキーが設定されていません。"
        
        # 各ページの画像とメタ情報を準備
        page_contents = []
        for i, item in enumerate(page_contents_for_answer, 1):
            idx = item["idx"]
            filename = item["filename"]
            page_num = item["page_num"]
            image_b64 = item["image_b64"]
            display_name = file_metadata.get(filename, {}).get("display_name", filename)
            
            page_contents.append({
                "rank": i,
                "filename": display_name,
                "page_num": page_num,
                "image_b64": image_b64,
                "llm_score": 1.0
            })
            
            print(f"   📄 {i}位: {display_name} P.{page_num}")
        
        # 🔄 共通プロンプト関数を使用
        prompt = _create_integration_prompt(query, page_contents)
        
        # LLMに複数画像を送信
        if provider == "ollama":
            print("🤖 Ollama (ローカルVLM) で統合回答生成")
            import requests
            
            # Ollama APIのエンドポイント
            ollama_url = "http://localhost:11434/api/generate"
            
            # モデル名
            ollama_model = model_name or "qwen2.5-vl:7b"
            print(f"   🤖 使用モデル: {ollama_model}")
            
            # 画像をBase64リストに変換
            images_b64 = [page["image_b64"] for page in page_contents]
            print(f"   📷 画像数: {len(images_b64)}枚")
            
            # Ollamaリクエスト
            payload = {
                "model": ollama_model,
                "prompt": prompt,
                "images": images_b64,
                "stream": False,
                "keep_alive": -1,  # 🚀 追加: モデルを常にメモリに保持
                "options": {
                    "num_predict": 500,  # 統合回答は長めに生成
                    "temperature": 0.3
                }
            }
            
            try:
                print(f"   📤 Ollama APIに送信中...")
                response = requests.post(ollama_url, json=payload, timeout=120)
                response.raise_for_status()
                result = response.json()
                integrated_answer = result.get("response", "").strip()
                print(f"   📥 Ollama応答受信: {len(integrated_answer)}文字")
            except requests.exceptions.ConnectionError:
                raise Exception("Ollamaサーバーに接続できません。Ollamaが起動しているか確認してください（http://localhost:11434）")
            except requests.exceptions.Timeout:
                raise Exception("Ollama APIがタイムアウトしました（120秒）。大きなファイルや複数ページの場合、時間がかかる場合があります。")
            except Exception as e:
                raise Exception(f"Ollama API エラー: {str(e)}")
        
        elif provider == "gemini":
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            
            # 画像をPIL Imageに変換（Gemini APIはPIL形式を要求）
            images = []
            for page in page_contents:
                image_bytes = base64.b64decode(page["image_b64"])
                pil_image = Image.open(io.BytesIO(image_bytes))
                images.append(pil_image)
            
            print(f"   📷 画像をPIL形式に変換: {len(images)}枚（Gemini API要求仕様）")
            
            # モデル選択（設定で登録されたモデル名を優先）
            if not model_name:
                raise Exception("モデル名が設定されていません。設定ページでモデルを登録してください。")
            
            # ユーザーが指定したモデル名をそのまま使用（自動補正なし）
            selected_model = model_name
            
            # モデルを作成（設定したモデル名をそのまま使用）
            try:
                model = genai.GenerativeModel(selected_model)
                print(f"   ✅ モデル選択成功: {selected_model}")
            except Exception as e:
                print(f"   ❌ モデル作成失敗: {e}")
                
                # エラー時に利用可能なモデル一覧を表示
                print(f"\n   🔍 利用可能なGeminiモデル一覧を確認中...")
                try:
                    available_models = []
                    for m in genai.list_models():
                        if 'generateContent' in m.supported_generation_methods:
                            available_models.append(m.name)
                            print(f"      ✅ {m.name}")
                    
                    if available_models:
                        print(f"\n   💡 推奨: 設定画面で上記のモデル名を使用してください（models/ プレフィックス付き）")
                except Exception as list_error:
                    print(f"   ❌ モデル一覧の取得に失敗: {list_error}")
                
                raise Exception(f"モデル '{selected_model}' の作成に失敗しました。設定ページでモデル名を確認してください。")
            
            # 複数画像 + プロンプトを送信
            content_parts = [prompt] + images
            
            print(f"   📡 Gemini APIに送信中（{len(images)}枚の画像）...")
            
            # 🚀 同期APIを別スレッドで実行（並列処理を可能に）
            response = await asyncio.to_thread(
                model.generate_content,
                content_parts
            )
            integrated_answer = response.text.strip()
            
        elif provider == "openai":
            import openai
            client = openai.OpenAI(api_key=api_key)
            
            # OpenAI GPT-4 Visionは複数画像対応
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt}
                    ] + [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{page['image_b64']}"
                            }
                        } for page in page_contents
                    ]
                }
            ]
            
            print(f"   📡 OpenAI APIに送信中（{len(page_contents)}枚の画像）...")
            response = client.chat.completions.create(
                model=model_name or "gpt-4o",
                messages=messages,
                max_tokens=800  # 統合回答用に適度な長さを確保
            )
            integrated_answer = response.choices[0].message.content.strip()
            
        elif provider == "claude":
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            
            # Claude も複数画像対応
            content_parts = [
                {"type": "text", "text": prompt}
            ] + [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": page["image_b64"]
                    }
                } for page in page_contents
            ]
            
            print(f"   📡 Claude APIに送信中（{len(page_contents)}枚の画像）...")
            response = client.messages.create(
                model=model_name or "claude-3-5-sonnet-20241022",
                max_tokens=1500,
                messages=[
                    {"role": "user", "content": content_parts}
                ]
            )
            integrated_answer = response.content[0].text.strip()
            
        else:
            integrated_answer = f"エラー: 未対応のプロバイダー '{provider}'"
        
        print(f"   ✅ 統合回答生成完了（{len(integrated_answer)}文字）")
        print(f"{'='*60}\n")
        
        return integrated_answer
        
    except Exception as e:
        print(f"   ❌ 統合回答生成エラー: {e}")
        import traceback
        traceback.print_exc()
        
        # エラー時はフォールバック回答
        fallback = f"申し訳ありません。回答の生成中にエラーが発生しました。\n\n"
        fallback += f"**参照ページ**:\n"
        for page in page_contents:
            fallback += f"- {page['filename']} ページ {page['page_num']}\n"
        fallback += f"\n**エラー詳細**: {str(e)}"
        
        return fallback

async def search_pages_streaming(req: SearchRequest):
    """
    🚀 ストリーミング対応の検索関数
    
    統合回答をリアルタイムでストリーミング表示
    """
    print(f"\n{'='*80}")
    print(f"🚀 ストリーミング検索開始")
    print(f"   クエリ: {req.query}")
    print(f"   LLM設定: {req.llm_config}")
    print(f"{'='*80}\n")
    
    try:
        # 初期化メッセージ（即座に送信）
        print("📤 初期化メッセージ送信")
        yield f"data: {json.dumps({'type': 'status', 'message': '検索を開始しています...'}, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0)  # ✅ クライアントへの送信を確実に完了させる
        
        if not page_index:
            yield f"data: {json.dumps({'type': 'error', 'message': '先にファイルをアップロードしてください'}, ensure_ascii=False)}\n\n"
            return
        
        # ColPaliスコアリング開始（ステップごとに進捗報告）
        print("🔍 ColPali検索開始（クエリ拡張あり）")
        yield f"data: {json.dumps({'type': 'status', 'message': f'ColPaliで{len(page_index)}ページから検索中（クエリ拡張）...'}, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0)  # ✅ クライアントへの送信を確実に完了させる
        
        # ⏱️ タイムスタンプ: ColPali検索開始
        colpali_start_time = time.time()
        
        # 🎯 LLMベースのクエリ拡張を使ったColPali検索
        colpali_scores, expanded_queries = await search_with_query_expansion(
            original_query=req.query,
            page_index=page_index,
            model=model,
            processor=processor,
            llm_config=req.llm_config  # LLM設定を渡す
        )
        
        # クエリ埋め込みも取得（ヒートマップ生成用）
        device = next(model.parameters()).device
        batch_queries = processor.process_queries([req.query]).to(device)
        with torch.no_grad():
            query_embeddings = model(**batch_queries)
        
        colpali_elapsed = time.time() - colpali_start_time
        print(f"✅ ColPali検索完了（{len(page_index)}ページ処理、{colpali_elapsed:.2f}秒、{len(expanded_queries)}個の拡張クエリ使用）")
        
        # 🎯 ColPaliスコア分析（デバッグ用）
        print(f"\n{'='*60}")
        print(f"📊 ColPaliスコア分析（ストリーミング - クエリ拡張後）")
        print(f"{'='*60}")
        print(f"   総ページ数: {len(colpali_scores)}")
        print(f"   スコア範囲: {min(colpali_scores):.2f} - {max(colpali_scores):.2f}")
        print(f"   平均スコア: {np.mean(colpali_scores):.2f}")
        print(f"   中央値: {np.median(colpali_scores):.2f}")
        print(f"\n📈 上位10ページのスコア:")
        top_10_indices = np.argsort(colpali_scores)[::-1][:10]
        for rank, idx in enumerate(top_10_indices, 1):
            page = page_index[idx]
            score = colpali_scores[idx]
            filename = page.get('filename', '不明')
            page_num = page.get('page_num', '?')
            display_name = file_metadata.get(filename, {}).get('display_name', filename)
            print(f"   {rank:2d}位: P.{page_num:3} - スコア: {score:6.2f} - {display_name}")
        print(f"{'='*60}\n")
        
        # LLMスコアリング（AI要約なしの場合はスキップ）
        # llm_configがNoneまたはapi_keyが空の場合は「AI要約なし」モード
        use_llm_scoring = bool(req.llm_config and req.llm_config.get("api_key"))
        
        print(f"   📊 LLMスコアリング判定:")
        print(f"      llm_config: {req.llm_config}")
        print(f"      api_key: {req.llm_config.get('api_key', '') if req.llm_config else 'なし'}")
        print(f"      use_llm_scoring: {use_llm_scoring}")
        
        if not use_llm_scoring:
            # 🚀 AI要約なし: ColPaliスコアのみで候補ページを表示
            print("   ℹ️  AI要約なしモード: ColPaliスコアのみで検索")
            yield f"data: {json.dumps({'type': 'status', 'message': 'ColPaliスコアで候補ページを抽出中...'}, ensure_ascii=False)}\n\n"
            
            # 上位10ページを候補として選択
            candidate_count = min(10, len(page_index))
            candidate_indices = np.argsort(colpali_scores)[::-1][:candidate_count]
            
            print(f"   📊 候補ページ数: {candidate_count}ページ")
            
            # ⏱️ タイムスタンプ: メタ情報構築開始
            meta_start_time = time.time()
            
            # 参照ページ情報を構築
            referenced_pages_meta = []
            for rank, idx in enumerate(candidate_indices, 1):
                filename = page_index[idx]["filename"]
                display_name = file_metadata.get(filename, {}).get("display_name", filename)
                
                referenced_pages_meta.append({
                    "page_num": int(page_index[idx]["page_num"]) if isinstance(page_index[idx]["page_num"], (np.integer, np.int64)) else page_index[idx]["page_num"],
                    "filename": page_index[idx]["filename"],
                    "display_name": display_name,
                    "score": float(colpali_scores[idx] * 100) if isinstance(colpali_scores[idx], (np.floating, np.float64)) else colpali_scores[idx] * 100,
                    "colpali_score": float(colpali_scores[idx] * 100) if isinstance(colpali_scores[idx], (np.floating, np.float64)) else colpali_scores[idx] * 100,
                    "llm_score": 0.0,  # LLMスコアなし
                    "page_idx": int(idx) if isinstance(idx, (np.integer, np.int64)) else idx,
                    "rank": rank
                })
            
            # JSON変換を安全に実行
            referenced_pages_meta_safe = convert_to_json_serializable(referenced_pages_meta)
            
            meta_elapsed = time.time() - meta_start_time
            
            # メタ情報を先に送信
            print(f"   📤 メタ情報送信: {len(referenced_pages_meta_safe)}ページ（ColPaliのみ、{meta_elapsed:.2f}秒）")
            yield f"data: {json.dumps({'type': 'pages_meta', 'referenced_pages': referenced_pages_meta_safe, 'total_pages_analyzed': len(page_index)}, ensure_ascii=False)}\n\n"
            
            # 各ページの画像を個別に送信（アップロード時に圧縮済み）
            image_send_start_time = time.time()
            print(f"   📤 画像送信開始: {candidate_count}ページ（事前圧縮済み）")
            
            total_image_size = 0
            for i, idx in enumerate(candidate_indices):
                idx_int = int(idx) if isinstance(idx, (np.integer, np.int64)) else idx
                
                # オリジナル画像を使用
                image_b64_original = page_index[idx_int]["image_b64"]
                total_image_size += len(image_b64_original)
                
                image_data = {
                    "type": "page_image",
                    "page_idx": i,
                    "image_b64": image_b64_original
                }
                
                yield f"data: {json.dumps(image_data, ensure_ascii=False)}\n\n"
            
            image_send_elapsed = time.time() - image_send_start_time
            print(f"   ✅ 画像送信完了: {candidate_count}ページ（オリジナル画質、{image_send_elapsed:.2f}秒、合計{total_image_size/1024/1024:.2f}MB）")
            
            # AI要約なしのメッセージ
            no_ai_message = f"ColPaliの視覚的類似度により、上位{candidate_count}ページの候補を抽出しました。\n\n詳細な回答が必要な場合は、LLMモデルを選択してください。"
            yield f"data: {json.dumps({'type': 'chunk', 'text': no_ai_message}, ensure_ascii=False)}\n\n"
            
            # 完了メッセージ
            print(f"\n✅ 検索完了（AI要約なし、{candidate_count}ページ表示、処理時間短縮）")
            yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
            return
        
        yield f"data: {json.dumps({'type': 'status', 'message': 'VLMで回答の有無を判定中...'}, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0)  # ✅ クライアントへの送信を確実に完了させる
        
        # 🎯 候補ページ数の動的調整（ストリーミング版 - 改善版）
        max_score = max(colpali_scores)
        min_score = min(colpali_scores)
        score_range = max_score - min_score
        sorted_scores = sorted(colpali_scores, reverse=True)
        
        # 方法1: 閾値ベース（最高スコアの85%以上 - より厳しく）
        threshold_ratio = 0.85
        threshold = max_score * threshold_ratio
        threshold_candidates = [i for i, score in enumerate(colpali_scores) if score >= threshold]
        threshold_count = len(threshold_candidates)
        
        # 方法2: スコアの急降下を検出（エルボーポイント - 改善版）
        score_diffs = np.diff(sorted_scores)
        
        if len(score_diffs) > 0 and len(sorted_scores) > 1:
            # スコア差が小さい場合の特別処理
            if score_range < 5.0:  # スコア差が5点未満の場合
                # スコア差が小さい → 上位10-15ページを候補に
                elbow_count = min(12, len(sorted_scores))
                print(f"   💡 スコア差が小さい（{score_range:.2f}点）ため、上位{elbow_count}ページを候補化")
            else:
                # 通常のエルボーポイント検出
                avg_diff = np.mean(np.abs(score_diffs))
                std_diff = np.std(np.abs(score_diffs))
                threshold_diff = avg_diff + std_diff * 0.5  # 平均 + 0.5標準偏差
                
                elbow_candidates = []
                for i, diff in enumerate(score_diffs):
                    if abs(diff) < threshold_diff:  # 緩やかな下降
                        elbow_candidates.append(i)
                    else:  # 急降下
                        break
                elbow_count = min(len(elbow_candidates) + 1, 15)  # 最大15ページ
        else:
            elbow_count = 6
        
        # 🎯 候補ページ数を固定5ページに設定（動的調整を無効化）
        candidate_count = 5  # 目標: 候補5ページで関連資料を網羅
        
        print(f"\n🎯 候補ページ数: 固定5ページ（動的調整無効 - ストリーミング）")
        print(f"   スコア範囲: {min_score:.2f} - {max_score:.2f} (差: {score_range:.2f})")
        print(f"   📊 最終決定: {candidate_count}ページ（固定値）\n")
        
        candidate_indices = np.argsort(colpali_scores)[::-1][:candidate_count]
        
        # LLMスコアリング（並列）
        async def rate_limited_llm_score(idx):
            page_num = page_index[idx]['page_num']
            task_start_time = time.time()
            start_timestamp = time.strftime("%H:%M:%S", time.localtime())
            print(f"   🚀 [{start_timestamp}] P.{page_num} - 並列処理開始（ストリーミング）")
            
            result = await generate_llm_relevance_score_with_cache(
                req.query,
                page_index[idx],
                req.llm_config
            )
            
            task_elapsed = time.time() - task_start_time
            complete_timestamp = time.strftime("%H:%M:%S", time.localtime())
            print(f"   ✅ [{complete_timestamp}] P.{page_num} - 並列処理完了（所要時間: {task_elapsed:.2f}秒）")
            
            return result
        
        # 並列実行開始ログ
        parallel_start_timestamp = time.strftime("%H:%M:%S", time.localtime())
        print(f"\n{'='*60}")
        print(f"   🚀 [{parallel_start_timestamp}] VLM並列判定開始（回答有無の判定）")
        print(f"   📊 候補ページ: {[page_index[idx]['page_num'] for idx in candidate_indices]}")
        print(f"   💡 {len(candidate_indices)}ページを同時処理します")
        print(f"{'='*60}\n")
        parallel_start_time = time.time()
        
        # 明示的にコルーチンのリストを作成（重要：ループで作成）
        print(f"   📝 コルーチンオブジェクトを事前作成...\n")
        coroutines = []
        for idx in candidate_indices:
            coro = rate_limited_llm_score(idx)
            coroutines.append(coro)
            print(f"   ✅ P.{page_index[idx]['page_num']}のコルーチン作成完了")
        
        # 並列実行の進捗メッセージを送信
        yield f"data: {json.dumps({'type': 'status', 'message': f'{len(coroutines)}ページを並列処理中...'}, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0)  # ✅ クライアントへの送信を確実に完了させる
        
        print(f"\n   🚀 asyncio.gather()で{len(coroutines)}個のタスクを並列実行...\n")
        llm_results_list = await asyncio.gather(*coroutines, return_exceptions=True)
        
        # 並列実行完了ログ
        elapsed = time.time() - parallel_start_time
        parallel_end_timestamp = time.strftime("%H:%M:%S", time.localtime())
        print(f"\n{'='*60}")
        print(f"   ⚡ [{parallel_end_timestamp}] 並列実行完了: {elapsed:.2f}秒")
        print(f"   💡 並列処理が正しく動作していれば、所要時間は最も遅いタスクとほぼ同じになります")
        print(f"   💡 順次処理の場合は、全タスクの合計時間になります")
        print(f"{'='*60}\n")
        
        # 🚀 回答有無の判定結果を保存
        pages_with_answer = []  # 回答ありと判定されたページのリスト
        
        for idx, result in zip(candidate_indices, llm_results_list):
            if isinstance(result, Exception):
                print(f"   ⚠️ P.{page_index[idx]['page_num']} のVLM判定エラー: {str(result)[:100]}")
                print(f"   エラー詳細: {type(result).__name__}: {result}")
                continue
            else:
                # YES/NO判定のみ
                has_answer = result
                
                if has_answer:
                    pages_with_answer.append(idx)
                    print(f"   ✅ P.{page_index[idx]['page_num']}: 回答あり")
                else:
                    print(f"   ❌ P.{page_index[idx]['page_num']}: 回答なし")
        
        print(f"\n{'='*60}")
        print(f"🎯 VLM判定結果")
        print(f"   総候補数: {len(candidate_indices)}ページ")
        print(f"   回答あり: {len(pages_with_answer)}ページ")
        print(f"   回答なし: {len(candidate_indices) - len(pages_with_answer)}ページ")
        print(f"{'='*60}\n")
        
        # 回答ありのページがない場合
        if not pages_with_answer:
            yield f"data: {json.dumps({'type': 'chunk', 'text': '申し訳ございません。質問に対する回答が含まれるページが見つかりませんでした。'}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
            return
        
        # 回答ありのページをColPaliスコア順にソート
        pages_with_answer_sorted = sorted(pages_with_answer, key=lambda idx: colpali_scores[idx], reverse=True)
        
        print(f"📄 回答ありのページ（ColPaliスコア順）:")
        for rank, idx in enumerate(pages_with_answer_sorted, 1):
            print(f"   {rank}位: P.{page_index[idx]['page_num']} - ColPaliスコア={colpali_scores[idx]:.2f}")
        
        # 参照ページ情報を構築（画像は別送信）
        referenced_pages_meta = []
        for idx in pages_with_answer_sorted:
            filename = page_index[idx]["filename"]
            display_name = file_metadata.get(filename, {}).get("display_name", filename)
            
            # ColPaliスコアをスケーリング（表示用）
            colpali_scaled = colpali_scores[idx] * 100
            
            referenced_pages_meta.append({
                "page_num": int(page_index[idx]["page_num"]) if isinstance(page_index[idx]["page_num"], (np.integer, np.int64)) else page_index[idx]["page_num"],
                "filename": page_index[idx]["filename"],
                "display_name": display_name,
                "score": float(colpali_scaled),  # ColPaliスコアのみ
                "colpali_score": float(colpali_scaled),
                "llm_score": 0.0,
                "page_idx": int(idx) if isinstance(idx, (np.integer, np.int64)) else idx  # 画像取得用のインデックス
            })
        
        # JSON変換を安全に実行
        referenced_pages_meta_safe = convert_to_json_serializable(referenced_pages_meta)
        
        # メタ情報を先に送信（画像なし）
        print(f"\n📤 メタ情報送信: {len(referenced_pages_meta_safe)}ページ")
        yield f"data: {json.dumps({'type': 'pages_meta', 'referenced_pages': referenced_pages_meta_safe, 'total_pages_analyzed': int(candidate_count)}, ensure_ascii=False)}\n\n"
        
        # 各ページの画像を個別に送信（JSONサイズ削減、事前圧縮済み）
        for i, idx in enumerate(pages_with_answer_sorted):
            idx_int = int(idx) if isinstance(idx, (np.integer, np.int64)) else idx
            print(f"📤 画像送信: ページ {i}（オリジナル画質）")
            
            # オリジナル画像を使用
            image_b64_original = page_index[idx_int]["image_b64"]
            
            image_data = {
                "type": "page_image",
                "page_idx": i,
                "image_b64": image_b64_original
            }
            yield f"data: {json.dumps(image_data, ensure_ascii=False)}\n\n"
        
        # 🚀 統合回答を生成
        print(f"\n🎯 統合回答生成開始（{len(pages_with_answer_sorted)}ページ）")
        yield f"data: {json.dumps({'type': 'status', 'message': f'{len(pages_with_answer_sorted)}ページから統合回答を生成中...'}, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0)
        
        # 統合回答生成用の準備
        page_contents_for_answer = []
        for idx in pages_with_answer_sorted:
            page_contents_for_answer.append({
                "idx": idx,
                "filename": page_index[idx]["filename"],
                "page_num": page_index[idx]["page_num"],
                "image_b64": page_index[idx]["image_b64"]
            })
        
        # 統合回答をストリーミング生成
        async for chunk in generate_integrated_answer_streaming(req.query, page_contents_for_answer, page_index, req.llm_config):
            # SSE形式に変換
            yield f"data: {json.dumps({'type': 'chunk', 'text': chunk}, ensure_ascii=False)}\n\n"
        
        # 完了メッセージ
        print(f"\n✅ 検索完了（統合回答表示）")
        yield f"data: {json.dumps({'type': 'done'}, ensure_ascii=False)}\n\n"
        
    except Exception as e:
        print(f"❌ ストリーミング検索エラー: {e}")
        import traceback
        traceback.print_exc()
        yield f"data: {json.dumps({'type': 'error', 'message': str(e)}, ensure_ascii=False)}\n\n"

async def generate_integrated_answer_streaming(query: str, page_contents_for_answer: list, page_index: list, llm_config: dict):
    """
    🚀 統合回答をストリーミング生成
    
    Args:
        query: ユーザーの質問
        page_contents_for_answer: 回答生成用のページ情報リスト（各要素は {"idx": int, "filename": str, "page_num": int, "image_b64": str}）
        page_index: 全ページのインデックス
        llm_config: LLM設定
    """
    print(f"\n{'='*60}")
    print(f"🚀 generate_integrated_answer_streaming 開始")
    print(f"   質問: {query}")
    print(f"   参照ページ数: {len(page_contents_for_answer)}")
    print(f"   プロバイダー: {llm_config.get('provider')}")
    print(f"{'='*60}\n")
    
    try:
        provider = llm_config.get("provider")
        model_name = llm_config.get("model_name") or llm_config.get("model", "")
        api_key = llm_config.get("api_key", "")
        
        # Ollama以外はAPIキーが必要
        if provider != "ollama" and not api_key:
            print("❌ APIキーが設定されていません")
            yield "エラー: APIキーが設定されていません。"
            return
        
        print(f"✅ プロバイダー確認: {provider}, モデル: {model_name}")
        
        # 各ページの画像とメタ情報を準備（画像圧縮付き）
        page_contents = []
        for i, item in enumerate(page_contents_for_answer, 1):
            idx = item["idx"]
            page_data = page_index[idx]
            filename = page_data["filename"]
            page_num = page_data["page_num"]
            display_name = file_metadata.get(filename, {}).get("display_name", filename)
            
            # 🚀 統合回答生成にはVLM用画像を使用
            # image_b64_vlm: 1024px、品質90%（VLM判定と同じ品質）
            image_b64 = page_data.get("image_b64_vlm", page_data["image_b64"])
            
            # 使用した画像の種類をログ出力
            if "image_b64_vlm" in page_data:
                vlm_size = len(page_data["image_b64_vlm"])
                print(f"   ✅ VLM用画像を使用: {vlm_size} bytes（1024px、88%）")
            else:
                print(f"   ⚠️ オリジナル画像を使用: {len(image_b64)} bytes（圧縮なし）")
            
            page_contents.append({
                "rank": i,
                "filename": display_name,
                "page_num": page_num,
                "image_b64": image_b64
            })
        
        # 🔄 共通プロンプト関数を使用
        prompt = _create_integration_prompt(query, page_contents)
        
        # Ollamaストリーミング
        if provider == "ollama":
            print("🤖 Ollama (ローカルVLM) でストリーミング生成")
            import requests
            
            # Ollama APIのエンドポイント
            ollama_url = "http://localhost:11434/api/generate"
            
            # モデル名
            ollama_model = model_name or "qwen2.5-vl:7b"
            print(f"   🤖 使用モデル: {ollama_model}")
            
            # 画像をBase64リストに変換
            images_b64 = [page["image_b64"] for page in page_contents]
            print(f"   📷 画像数: {len(images_b64)}枚")
            
            # Ollamaストリーミングリクエスト（GPU固定）
            payload = {
                "model": ollama_model,
                "prompt": prompt,
                "images": images_b64,
                "stream": True,  # ストリーミング有効
                "keep_alive": -1,  # 🚀 モデルを常にメモリに保持
                "options": {
                    "num_predict": 300,
                    "temperature": 0.3
                }
            }
            
            print(f"   🖥️  GPU優先モードで実行")
            
            try:
                print(f"   📤 Ollamaストリーミングリクエスト送信...")
                response = requests.post(ollama_url, json=payload, stream=True, timeout=300)
                response.raise_for_status()
                
                chunk_count = 0
                total_text = ""
                for line in response.iter_lines():
                    if line:
                        chunk_count += 1
                        result = json.loads(line)
                        if "response" in result:
                            text = result["response"]
                            total_text += text
                            yield text
                
                print(f"   ✅ Ollamaストリーミング完了（{chunk_count}チャンク、合計{len(total_text)}文字）")
                
                if len(total_text) == 0:
                    print(f"   ⚠️ 警告: Ollamaが空の応答を返しました")
                    yield "\n\n⚠️ エラー: AIが応答を生成できませんでした。画像の品質を確認してください。"
                
            except requests.exceptions.ConnectionError:
                yield "\n\nエラー: Ollamaサーバーに接続できません。"
            except requests.exceptions.Timeout:
                yield "\n\nエラー: タイムアウト（120秒）"
            except Exception as e:
                yield f"\n\nエラー: {str(e)}"
        
        # Geminiストリーミング
        elif provider == "gemini":
            print("🤖 Gemini APIでストリーミング生成を開始")
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            
            # 画像をPIL Imageに変換（Gemini APIはPIL形式を要求）
            images = []
            for page in page_contents:
                image_bytes = base64.b64decode(page["image_b64"])
                pil_image = Image.open(io.BytesIO(image_bytes))
                images.append(pil_image)
            
            print(f"   📷 画像をPIL形式に変換: {len(images)}枚（Gemini API要求仕様）")
            
            # モデル選択（設定で登録されたモデル名を優先）
            if not model_name:
                raise Exception("モデル名が設定されていません。設定ページでモデルを登録してください。")
            
            # ユーザーが指定したモデル名をそのまま使用（自動補正なし）
            selected_model = model_name
            
            print(f"   🤖 使用モデル: {selected_model}")
            
            try:
                model = genai.GenerativeModel(selected_model)
                
                # ストリーミング生成
                content_parts = [prompt] + images
                print(f"   📤 ストリーミングリクエスト送信...")
                response = model.generate_content(content_parts, stream=True)
                
                chunk_count = 0
                total_chars = 0
                for chunk in response:
                    if chunk.text:
                        chunk_count += 1
                        text = chunk.text
                        total_chars += len(text)
                        
                        # チャンクをそのまま送信（一括表示）
                        yield text
                
                print(f"   ✅ Geminiストリーミング完了（{chunk_count}チャンク、合計{total_chars}文字）")
            
            except Exception as gemini_error:
                print(f"   ❌ Geminiエラー: {gemini_error}")
                
                # エラー時に利用可能なモデル一覧を表示
                print(f"\n   🔍 利用可能なGeminiモデル一覧を確認中...")
                try:
                    available_models = []
                    for m in genai.list_models():
                        if 'generateContent' in m.supported_generation_methods:
                            available_models.append(m.name)
                            print(f"      ✅ {m.name}")
                    
                    if available_models:
                        print(f"\n   💡 推奨: 設定画面で上記のモデル名を使用してください（models/ プレフィックス付き）")
                except Exception as list_error:
                    print(f"   ❌ モデル一覧の取得に失敗: {list_error}")
                
                yield f"\n\nエラー: Geminiモデル '{selected_model}' が利用できません。設定を確認してください。"
        
        # OpenAI / Claude は現時点でストリーミングをスキップ（通常モードと同じ）
        else:
            # フォールバック: 通常の統合回答生成
            answer = await generate_integrated_answer(query, relevant_pages, page_index, llm_config)
            yield answer
            
    except Exception as e:
        print(f"❌ ストリーミング生成エラー: {e}")
        import traceback
        traceback.print_exc()
        yield f"\n\nエラー: {str(e)}"

@app.delete("/clear")
async def clear_index():
    """インデックスをクリア"""
    global page_index, file_metadata
    page_index = []
    file_metadata = {}
    
    # キャッシュファイルも削除
    try:
        if os.path.exists("index_cache.pkl"):
            os.remove("index_cache.pkl")
            print("🗑️  インデックスキャッシュを削除しました")
        if os.path.exists("file_metadata.pkl"):
            os.remove("file_metadata.pkl")
            print("🗑️  ファイルメタデータを削除しました")
    except Exception as e:
        print(f"⚠️  キャッシュ削除エラー: {e}")
    
    return {"message": "インデックスをクリアしました"}

@app.post("/cancel_upload")
async def cancel_upload():
    """アップロードをキャンセル"""
    global upload_cancel_flag
    upload_cancel_flag = True
    print("⚠️  アップロードキャンセルリクエストを受信しました")
    return {"message": "アップロードをキャンセルしています..."}

@app.get("/files")
async def get_files():
    """アップロード済みファイル一覧を取得"""
    global file_metadata
    
    files_list = []
    for filename, metadata in file_metadata.items():
        # display_nameが設定されていない場合は元のファイル名を使用
        display_name = metadata.get("display_name", filename)
        
        files_list.append({
            "filename": filename,  # 内部管理用の元ファイル名
            "display_name": display_name,  # 表示用の名前
            "pages": len(metadata["pages"]),
            "size": metadata["size"],
            "size_mb": round(metadata["size"] / (1024 * 1024), 2),
            "upload_time": metadata["upload_time"],
            "page_list": metadata["pages"]
        })
    
    return {
        "files": files_list,
        "total_files": len(files_list),
        "total_pages": len(page_index)
    }

@app.get("/files/{filename}/pages")
async def get_file_pages(filename: str):
    """指定ファイルの全ページ画像を取得"""
    global page_index, file_metadata
    
    if filename not in file_metadata:
        raise HTTPException(404, f"ファイル '{filename}' が見つかりません")
    
    # このファイルの全ページを取得
    file_pages = [p for p in page_index if p["filename"] == filename]
    
    # ページ番号順にソート
    file_pages_sorted = sorted(file_pages, key=lambda x: x["page_num"])
    
    # 返すデータを整形
    pages_data = []
    for page in file_pages_sorted:
        pages_data.append({
            "page_num": page["page_num"],
            "image_b64": page["image_b64"],
            "filename": page["filename"]
        })
    
    return {
        "filename": filename,
        "display_name": file_metadata[filename].get("display_name", filename),
        "total_pages": len(pages_data),
        "pages": pages_data
    }

@app.delete("/files/{filename}")
async def delete_file(filename: str):
    """特定のファイルをインデックスから削除"""
    global page_index, file_metadata
    
    if filename not in file_metadata:
        raise HTTPException(404, f"ファイル '{filename}' が見つかりません")
    
    # ファイルのページをインデックスから削除
    page_index = [p for p in page_index if p["filename"] != filename]
    
    # メタデータから削除
    del file_metadata[filename]
    
    # 保存
    try:
        with open("index_cache.pkl", "wb") as f:
            pickle.dump(page_index, f)
        with open("file_metadata.pkl", "wb") as f:
            pickle.dump(file_metadata, f)
    except Exception as e:
        print(f"⚠️  保存エラー: {e}")
    
    print(f"🗑️  ファイル '{filename}' を削除しました")
    return {"message": f"ファイル '{filename}' を削除しました"}

@app.put("/files/rename")
async def rename_file(req: RenameRequest):
    """ファイルの表示名を変更"""
    global file_metadata
    
    if req.old_filename not in file_metadata:
        raise HTTPException(404, f"ファイル '{req.old_filename}' が見つかりません")
    
    # 新しい表示名のバリデーション
    if not req.new_display_name or req.new_display_name.strip() == "":
        raise HTTPException(400, "表示名を入力してください")
    
    # display_nameを更新（元のファイル名は変更しない）
    file_metadata[req.old_filename]["display_name"] = req.new_display_name.strip()
    
    # メタデータを保存
    try:
        with open("file_metadata.pkl", "wb") as f:
            pickle.dump(file_metadata, f)
    except Exception as e:
        print(f"⚠️  保存エラー: {e}")
        raise HTTPException(500, f"保存エラー: {e}")
    
    print(f"✏️  ファイル '{req.old_filename}' の表示名を '{req.new_display_name}' に変更しました")
    
    return {
        "message": f"ファイル名を '{req.new_display_name}' に変更しました",
        "old_filename": req.old_filename,
        "new_display_name": req.new_display_name
    }

@app.post("/save_index")
async def save_index():
    """現在のインデックスを手動で保存"""
    global page_index
    
    if not page_index:
        raise HTTPException(400, "保存するインデックスがありません")
    
    try:
        with open("index_cache.pkl", "wb") as f:
            pickle.dump(page_index, f)
        
        return {
            "message": f"インデックスを保存しました（{len(page_index)}ページ）",
            "pages": len(page_index)
        }
    except Exception as e:
        raise HTTPException(500, f"保存エラー: {e}")

@app.get("/status")
async def get_status():
    """システムステータスを取得"""
    return {
        "demo_mode": demo_mode,
        "indexed_pages": len(page_index),
        "indexed_files": len(file_metadata),
        "model": "colqwen2-v1.0" if not demo_mode else "デモモード（モデル未ロード）",
        "message": "実運用モード" if not demo_mode else "デモモード: ダミーデータで動作中"
    }

@app.get("/upload_progress")
async def get_upload_progress():
    """アップロード進捗を取得"""
    return {
        "is_uploading": upload_progress["is_uploading"],
        "filename": upload_progress["filename"],
        "current_page": upload_progress["current_page"],
        "total_pages": upload_progress["total_pages"],
        "percentage": upload_progress["percentage"]
    }

def _generate_dummy_image(page_num: int) -> str:
    """デモ用のダミー画像を生成"""
    img = Image.new("RGB", (400, 560), color=(240, 240, 245))
    draw = ImageDraw.Draw(img)
    
    draw.rectangle([20, 20, 380, 540], outline=(100, 100, 200), width=2)
    draw.text((30, 30), f"デモページ {page_num}", fill=(50, 50, 150))
    draw.text((30, 70), "業務マニュアル サンプル", fill=(80, 80, 80))
    draw.text((30, 110), "このページには業務手順の説明が", fill=(100, 100, 100))
    draw.text((30, 140), "記載されています。", fill=(100, 100, 100))
    draw.text((30, 180), "ColPaliはページ全体を画像として", fill=(100, 100, 100))
    draw.text((30, 210), "処理するため、テキスト・図表・", fill=(100, 100, 100))
    draw.text((30, 240), "レイアウトを含めた検索が可能です。", fill=(100, 100, 100))
    
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()

@app.get("/", response_class=HTMLResponse)
async def root():
    """メインページを返す"""
    return open("index.html", encoding="utf-8").read()

@app.get("/settings.html", response_class=HTMLResponse)
async def settings():
    """設定ページを返す"""
    try:
        return open("settings.html", encoding="utf-8").read()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="settings.html が見つかりません")

@app.get("/history.html", response_class=HTMLResponse)
async def history():
    """検索履歴ページを返す"""
    try:
        return open("history.html", encoding="utf-8").read()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="history.html が見つかりません")

# ================== 検索履歴 API ==================

class SearchHistoryItem(BaseModel):
    id: str
    search_datetime: str
    tool_name: str
    search_keyword: str
    top_k: int = 3  # 上位n件（3/5/10）- デフォルト3
    result_count: int = 0  # 実際の結果件数（デフォルト0）
    processing_time_sec: float  # 処理時間（秒）
    error_occurred: bool
    # 統合回答モード用のフィールド
    integrated_answer: str = ""  # 統合回答テキスト
    referenced_pages: list = []  # 参照ページのリスト
    total_pages_analyzed: int = 0  # 分析対象ページ数
    # フィードバック項目（検索1回に対して1回）
    used_model: str = "未入力"  # 使用したLLMモデル
    satisfaction: str = "未入力"  # 総合満足度
    result_was_target_document: str = "未入力"  # 対象の資料だったか
    result_was_target_page: str = "未入力"  # 対象のページだったか
    result_was_target_answer: str = "未入力"  # 対象の回答文だったか
    business_effect: str = "未入力"  # 業務効果
    actual_search_time_sec: Optional[float] = None  # 実際の検索時間（秒）- 自動計測
    remarks: str = ""  # 備考（自由記述）
    search_results: Optional[list] = None  # 検索結果を保存

@app.post("/api/history")
async def add_search_history(item: SearchHistoryItem):
    """検索履歴を追加"""
    global search_history
    
    try:
        print(f"📝 検索履歴を受信: id={item.id}")
        print(f"📝 keyword={item.search_keyword}")
        print(f"📝 model={item.used_model}")
        print(f"📝 result_count={item.result_count}")
        print(f"📝 processing_time={item.processing_time_sec}秒")
        
        # 履歴に追加
        search_history.append(item.dict())
        
        # ファイルに保存
        save_search_history()
        
        print(f"✅ 検索履歴を保存しました: {item.id}")
        return {"message": "検索履歴を保存しました", "id": item.id}
    except Exception as e:
        print(f"❌ 検索履歴保存エラー: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/history")
async def get_search_history():
    """検索履歴を取得"""
    global search_history
    
    # 検索日時の降順でソート
    sorted_history = sorted(
        search_history, 
        key=lambda x: x.get("search_datetime", ""), 
        reverse=True
    )
    
    return {
        "data": sorted_history,
        "total": len(sorted_history)
    }

@app.patch("/api/history/{history_id}")
async def update_search_history(history_id: str, updates: dict):
    """検索履歴を更新（フィードバック）"""
    global search_history
    
    # 該当する履歴を検索
    for item in search_history:
        if item.get("id") == history_id:
            # フィードバックデータを更新
            item.update(updates)
            
            # ファイルに保存
            save_search_history()
            
            return {"message": "フィードバックを保存しました", "id": history_id}
    
    raise HTTPException(status_code=404, detail="履歴が見つかりません")

@app.delete("/api/history/{history_id}")
async def delete_search_history_item(history_id: str):
    """特定の検索履歴を削除"""
    global search_history
    
    # 該当する履歴を検索
    initial_count = len(search_history)
    search_history = [item for item in search_history if item.get("id") != history_id]
    
    if len(search_history) == initial_count:
        raise HTTPException(status_code=404, detail="履歴が見つかりません")
    
    # ファイルに保存
    save_search_history()

# 🚀 高速化: ヒートマップのオンデマンド取得API
class HeatmapRequest(BaseModel):
    query: str
    filename: str
    page_num: int

@app.post("/api/heatmap")
async def get_heatmap(req: HeatmapRequest):
    """
    🚀 ヒートマップをオンデマンドで生成・取得
    
    検索結果表示時には生成せず、ユーザーがトグルボタンをクリックした時のみ生成
    """
    print(f"\n{'='*60}")
    print(f"🔥 ヒートマップリクエスト受信")
    print(f"   クエリ: {req.query}")
    print(f"   ファイル: {req.filename}")
    print(f"   ページ: {req.page_num}")
    print(f"{'='*60}\n")
    
    # ページデータを検索
    page_data = None
    for item in page_index:
        if item["filename"] == req.filename and item["page_num"] == req.page_num:
            page_data = item
            break
    
    if not page_data:
        raise HTTPException(status_code=404, detail="ページが見つかりません")
    
    if demo_mode:
        return {"heatmap_b64": ""}
    
    # クエリ埋め込み生成（MPS対応）
    device = next(model.parameters()).device
    batch_queries = processor.process_queries([req.query]).to(device)
    with torch.no_grad():
        query_embeddings = model(**batch_queries)
    
    # ヒートマップを生成
    heatmap_b64 = generate_attention_heatmap(
        req.query,
        page_data,
        query_embeddings
    )
    
    print(f"   ✅ ヒートマップ生成完了: {len(heatmap_b64)} bytes\n")
    
    return {"heatmap_b64": heatmap_b64}

@app.delete("/api/history")
async def clear_search_history():
    """全検索履歴を削除"""
    global search_history
    
    search_history = []
    
    # ファイルに保存（空配列）
    save_search_history()
    
    # ファイルを削除
    try:
        if os.path.exists("history_cache.json"):
            os.remove("history_cache.json")
    except Exception as e:
        print(f"⚠️  履歴ファイル削除失敗: {e}")
    
    return {"message": "すべての履歴を削除しました"}
