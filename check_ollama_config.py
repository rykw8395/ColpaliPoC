#!/usr/bin/env python3
"""
Ollama設定確認スクリプト
環境変数とプロセス状態をチェック
"""
import os
import subprocess
import sys

print("="*60)
print("🔍 Ollama設定確認")
print("="*60)

# 環境変数チェック
print("\n【環境変数】")
ollama_num_parallel = os.environ.get('OLLAMA_NUM_PARALLEL', '未設定')
ollama_max_loaded = os.environ.get('OLLAMA_MAX_LOADED_MODELS', '未設定')

print(f"OLLAMA_NUM_PARALLEL: {ollama_num_parallel}")
print(f"OLLAMA_MAX_LOADED_MODELS: {ollama_max_loaded}")

if ollama_num_parallel == '未設定':
    print("\n⚠️ 警告: OLLAMA_NUM_PARALLELが設定されていません")
    print("   → デフォルト値: 1（順次処理）")
    print("\n推奨設定:")
    print("  export OLLAMA_NUM_PARALLEL=6")
    print("  export OLLAMA_MAX_LOADED_MODELS=6")

# Ollamaプロセスチェック
print("\n【Ollamaプロセス】")
try:
    result = subprocess.run(
        ['ps', 'aux'],
        capture_output=True,
        text=True
    )
    
    ollama_processes = [line for line in result.stdout.split('\n') if 'ollama' in line.lower()]
    
    if ollama_processes:
        print(f"検出されたプロセス数: {len(ollama_processes)}")
        for i, proc in enumerate(ollama_processes, 1):
            # プロセス情報を簡潔に表示
            parts = proc.split()
            if len(parts) > 10:
                print(f"  {i}. PID={parts[1]}, Command={' '.join(parts[10:15])}")
    else:
        print("⚠️ Ollamaプロセスが見つかりません")
        
except Exception as e:
    print(f"エラー: {e}")

# Ollamaモデル状態チェック
print("\n【実行中のモデル】")
try:
    result = subprocess.run(
        ['ollama', 'ps'],
        capture_output=True,
        text=True,
        timeout=5
    )
    
    if result.returncode == 0:
        print(result.stdout)
    else:
        print("⚠️ ollamaコマンドが実行できません")
        
except subprocess.TimeoutExpired:
    print("⚠️ タイムアウト（5秒）")
except FileNotFoundError:
    print("⚠️ ollamaコマンドが見つかりません")
except Exception as e:
    print(f"エラー: {e}")

# 並列処理の推奨設定
print("\n" + "="*60)
print("📊 推奨設定")
print("="*60)
print("\n【macOS/Linux】")
print("  echo 'export OLLAMA_NUM_PARALLEL=6' >> ~/.zshrc")
print("  echo 'export OLLAMA_MAX_LOADED_MODELS=6' >> ~/.zshrc")
print("  source ~/.zshrc")
print("  pkill -9 ollama")
print("  ollama serve")

print("\n【Windows】")
print("  システム環境変数に追加:")
print("    OLLAMA_NUM_PARALLEL = 6")
print("    OLLAMA_MAX_LOADED_MODELS = 6")
print("  その後、Ollamaを再起動")

print("\n" + "="*60)
