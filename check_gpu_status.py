#!/usr/bin/env python3
"""
GPU状態確認スクリプト
PyTorchとColPaliモデルのGPU使用状況をチェック
"""
import torch
import subprocess

print("="*60)
print("🔍 GPU状態確認")
print("="*60)

# PyTorch GPU確認
print("\n【PyTorch】")
print(f"PyTorchバージョン: {torch.__version__}")
print(f"CUDA利用可能: {torch.cuda.is_available()}")
print(f"MPS (Apple Silicon) 利用可能: {torch.backends.mps.is_available()}")

if torch.cuda.is_available():
    print(f"CUDA デバイス数: {torch.cuda.device_count()}")
    print(f"現在のCUDAデバイス: {torch.cuda.current_device()}")
    print(f"CUDAデバイス名: {torch.cuda.get_device_name(0)}")
elif torch.backends.mps.is_available():
    print("✅ Apple Silicon GPU (MPS) が利用可能です")
else:
    print("⚠️ GPUが検出されません（CPU mode）")

# デバイス確認
print("\n【デフォルトデバイス】")
if torch.cuda.is_available():
    device = torch.device("cuda")
    print(f"デバイス: {device}")
elif torch.backends.mps.is_available():
    device = torch.device("mps")
    print(f"デバイス: {device}")
else:
    device = torch.device("cpu")
    print(f"デバイス: {device}")

# テストテンソルでGPU動作確認
print("\n【GPU動作テスト】")
try:
    test_tensor = torch.randn(1000, 1000)
    print(f"テストテンソル作成: {test_tensor.shape}")
    
    # GPUに転送
    if device.type != "cpu":
        test_tensor_gpu = test_tensor.to(device)
        print(f"✅ GPUへの転送成功: {test_tensor_gpu.device}")
        
        # 簡単な計算
        result = torch.matmul(test_tensor_gpu, test_tensor_gpu)
        print(f"✅ GPU計算成功: {result.shape}")
    else:
        print("⚠️ CPU modeで動作中")
except Exception as e:
    print(f"❌ エラー: {e}")

# Ollamaのプロセス確認
print("\n【Ollama GPU使用状況】")
try:
    result = subprocess.run(
        ['ollama', 'ps'],
        capture_output=True,
        text=True,
        timeout=5
    )
    
    if result.returncode == 0:
        print(result.stdout)
        
        # "GPU"という文字列が含まれているか確認
        if "GPU" in result.stdout or "100%" in result.stdout:
            print("✅ OllamaがGPUを使用しています")
        else:
            print("⚠️ OllamaがCPUで動作している可能性があります")
    else:
        print("⚠️ ollama psコマンドが失敗しました")
        
except Exception as e:
    print(f"❌ エラー: {e}")

# メモリ使用状況
print("\n【メモリ使用状況】")
if device.type == "mps":
    print("Apple Silicon: メモリ使用状況の取得はサポートされていません")
elif device.type == "cuda":
    try:
        print(f"GPU メモリ割り当て: {torch.cuda.memory_allocated() / 1024**3:.2f} GB")
        print(f"GPU メモリキャッシュ: {torch.cuda.memory_reserved() / 1024**3:.2f} GB")
    except:
        print("⚠️ GPU メモリ情報の取得に失敗")

print("\n" + "="*60)
print("📝 推奨アクション")
print("="*60)

if device.type == "cpu":
    print("\n⚠️ 警告: CPUモードで動作しています")
    print("\nApple Siliconの場合:")
    print("  1. PyTorchがMPSをサポートしているか確認")
    print("  2. app.pyでデバイスが正しく設定されているか確認")
    print("\nNVIDIA GPUの場合:")
    print("  1. CUDAツールキットがインストールされているか確認")
    print("  2. PyTorch CUDA版がインストールされているか確認")
elif device.type == "mps":
    print("\n✅ Apple Silicon GPU (MPS) で動作中")
    print("\nもしColPali検索が遅い場合:")
    print("  1. モデルロード時にデバイス指定を確認")
    print("  2. app.pyのdevice設定を確認")
    print("  3. PyTorchのバージョンを確認（2.0以上推奨）")
elif device.type == "cuda":
    print("\n✅ NVIDIA GPU (CUDA) で動作中")

print("\n" + "="*60)
