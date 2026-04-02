#!/usr/bin/env python3
"""
Ollama性能分析スクリプト
シンプルなテストリクエストで処理時間を計測
"""
import requests
import time
import base64
import json
from PIL import Image
from io import BytesIO

def create_test_image(size=(1024, 1024), quality=88):
    """テスト用画像を生成"""
    img = Image.new('RGB', size, color='white')
    buffer = BytesIO()
    img.save(buffer, format='JPEG', quality=quality)
    img_bytes = buffer.getvalue()
    return base64.b64encode(img_bytes).decode('utf-8')

def test_ollama_performance(model="qwen2.5vl:3b-q4_K_M", image_size=(1024, 1024), quality=88):
    """Ollamaの処理速度をテスト"""
    print("="*60)
    print("🔬 Ollama性能テスト")
    print("="*60)
    print(f"\nモデル: {model}")
    print(f"画像サイズ: {image_size[0]}x{image_size[1]}")
    print(f"画質: {quality}%")
    
    # テスト画像を生成
    print("\n📷 テスト画像を生成中...")
    image_b64 = create_test_image(size=image_size, quality=quality)
    image_size_kb = len(image_b64) / 1024
    print(f"✅ 画像サイズ: {image_size_kb:.1f} KB")
    
    # Ollamaにリクエスト送信
    url = "http://localhost:11434/api/generate"
    
    payload = {
        "model": model,
        "prompt": "Does this image contain text? Answer YES or NO.",
        "images": [image_b64],
        "stream": False,
        "options": {
            "num_predict": 10,
            "temperature": 0.1
        }
    }
    
    print(f"\n📤 Ollamaにリクエスト送信...")
    print(f"   URL: {url}")
    print(f"   Prompt: {payload['prompt']}")
    print(f"   Options: {payload['options']}")
    
    start_time = time.time()
    
    try:
        response = requests.post(url, json=payload, timeout=120)
        elapsed = time.time() - start_time
        
        if response.status_code == 200:
            result = response.json()
            answer = result.get('response', '（応答なし）')
            
            print(f"\n✅ 成功")
            print(f"   処理時間: {elapsed:.2f}秒")
            print(f"   応答: {answer}")
            
            # パフォーマンス評価
            print(f"\n📊 パフォーマンス評価:")
            if elapsed < 20:
                print(f"   ✅ 高速（20秒未満）")
            elif elapsed < 40:
                print(f"   ⚠️ やや遅い（20-40秒）")
            else:
                print(f"   ❌ 遅い（40秒以上）")
                print(f"   推奨: より軽量なモデルの使用を検討してください")
            
        else:
            print(f"\n❌ エラー: HTTP {response.status_code}")
            print(f"   内容: {response.text[:200]}")
            
    except requests.exceptions.Timeout:
        elapsed = time.time() - start_time
        print(f"\n❌ タイムアウト（{elapsed:.2f}秒）")
        print(f"   Ollamaの処理が120秒を超えました")
        
    except requests.exceptions.ConnectionError:
        print(f"\n❌ 接続エラー")
        print(f"   Ollamaが起動していない可能性があります")
        print(f"   実行: ollama serve")
        
    except Exception as e:
        print(f"\n❌ エラー: {e}")

if __name__ == "__main__":
    print("\n🚀 テスト1: 現在の設定（1024px、88%）")
    test_ollama_performance(
        model="qwen2.5vl:3b-q4_K_M",
        image_size=(1024, 1024),
        quality=88
    )
    
    print("\n" + "="*60)
    print("\n🚀 テスト2: 低解像度（768px、80%）")
    test_ollama_performance(
        model="qwen2.5vl:3b-q4_K_M",
        image_size=(768, 768),
        quality=80
    )
    
    print("\n" + "="*60)
    print("\n📝 結果の解釈:")
    print("  - テスト1とテスト2の処理時間を比較")
    print("  - 処理時間が40秒以上の場合、画像サイズの削減を推奨")
    print("  - 並列処理の効果を確認するため、check_ollama_config.pyも実行してください")
    print("\n" + "="*60)
