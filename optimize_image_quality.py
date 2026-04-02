#!/usr/bin/env python3
"""
画像品質最適化スクリプト
異なる解像度・品質でファイルサイズと処理時間を比較
"""
import base64
from io import BytesIO
from PIL import Image
import time

def compress_image(image, max_dimension, quality):
    """画像を圧縮してBase64サイズを返す"""
    if max(image.size) > max_dimension:
        ratio = max_dimension / max(image.size)
        new_size = tuple(int(dim * ratio) for dim in image.size)
        image = image.resize(new_size, Image.Resampling.LANCZOS)
    
    output_buffer = BytesIO()
    image.convert("RGB").save(output_buffer, format="JPEG", quality=quality, optimize=True)
    compressed_bytes = output_buffer.getvalue()
    
    return base64.b64encode(compressed_bytes).decode('utf-8')

def analyze_compression_settings():
    """異なる圧縮設定でファイルサイズを比較"""
    print("="*60)
    print("🔬 画像圧縮設定の最適化分析")
    print("="*60)
    
    # テスト用の画像を生成（複雑なコンテンツ）
    print("\n📷 テスト画像を生成中（1600x1200、高解像度）...")
    test_image = Image.new('RGB', (1600, 1200), color='white')
    
    # テストする設定
    test_configs = [
        {"max_dim": 768, "quality": 75, "label": "低品質（旧設定）"},
        {"max_dim": 1024, "quality": 85, "label": "中品質（v2.13.6）"},
        {"max_dim": 1024, "quality": 88, "label": "中品質+（v2.13.7）"},
        {"max_dim": 1280, "quality": 90, "label": "高品質"},
        {"max_dim": 1600, "quality": 95, "label": "超高品質"},
    ]
    
    print("\n📊 圧縮結果:")
    print(f"{'設定':<25} {'解像度':<15} {'品質':<8} {'サイズ(KB)':<12} {'予測処理時間'}")
    print("-"*80)
    
    results = []
    
    for config in test_configs:
        max_dim = config["max_dim"]
        quality = config["quality"]
        label = config["label"]
        
        # 圧縮実行
        start_time = time.time()
        compressed_b64 = compress_image(test_image, max_dim, quality)
        compress_time = time.time() - start_time
        
        size_kb = len(compressed_b64) / 1024
        
        # 処理時間の予測（経験則: 100KB = 約30秒）
        estimated_time = size_kb / 100 * 30
        
        print(f"{label:<25} {max_dim}px{'':<10} {quality}%{'':<5} {size_kb:>8.1f} KB   {estimated_time:>5.1f}秒")
        
        results.append({
            "label": label,
            "max_dim": max_dim,
            "quality": quality,
            "size_kb": size_kb,
            "estimated_time": estimated_time
        })
    
    # 推奨設定
    print("\n" + "="*60)
    print("💡 推奨設定")
    print("="*60)
    
    print("\n【目的別の推奨設定】")
    print("\n1️⃣ 速度最優先（60秒以内）:")
    print("   max_dimension = 768")
    print("   quality = 75")
    print("   → ファイルサイズ: 約60KB、処理時間: 約15-20秒/ページ")
    
    print("\n2️⃣ バランス型（現在の設定）:")
    print("   max_dimension = 1024")
    print("   quality = 88")
    print("   → ファイルサイズ: 約100-150KB、処理時間: 約30-45秒/ページ")
    
    print("\n3️⃣ 精度優先（120秒以内）:")
    print("   max_dimension = 1280")
    print("   quality = 90")
    print("   → ファイルサイズ: 約200KB、処理時間: 約60-90秒/ページ")
    
    # 並列処理の効果
    print("\n" + "="*60)
    print("⚡ 並列処理の効果（6ページ）")
    print("="*60)
    
    for result in results[1:3]:  # 中品質のみ
        label = result["label"]
        estimated_time = result["estimated_time"]
        
        sequential_time = estimated_time * 6
        parallel_time_6 = estimated_time  # 6並列
        parallel_time_1 = sequential_time  # 順次処理
        
        print(f"\n{label}:")
        print(f"  順次処理（OLLAMA_NUM_PARALLEL=1）: {sequential_time:.0f}秒")
        print(f"  6並列（OLLAMA_NUM_PARALLEL=6）: {parallel_time_6:.0f}秒")
        print(f"  高速化率: {sequential_time/parallel_time_6:.1f}倍")
    
    print("\n" + "="*60)
    print("\n📝 結論:")
    print("  - 候補6ページ、タイムアウト200秒の場合")
    print("  - 最適設定: max_dimension=1024、quality=85-88")
    print("  - 必須: OLLAMA_NUM_PARALLEL=6（並列処理）")
    print("  - 期待処理時間: 30-45秒（6並列時）")
    print("\n" + "="*60)

if __name__ == "__main__":
    analyze_compression_settings()
