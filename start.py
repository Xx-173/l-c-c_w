#!/usr/bin/env python3
"""
智能运维监控助手 - 启动脚本
同时启动后台监控服务和可视化界面
"""
import os
import sys
import time
import subprocess
import signal
import platform

def is_windows():
    """判断是否为Windows系统"""
    return platform.system() == "Windows"

def start_process(name, command, cwd=None):
    """启动子进程"""
    if cwd is None:
        cwd = os.getcwd()
    
    print(f"🚀 启动 {name}...")
    try:
        if is_windows():
            # Windows 使用 CREATE_NEW_PROCESS_GROUP 创建独立进程组
            process = subprocess.Popen(
                command,
                cwd=cwd,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
        else:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                start_new_session=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
        
        # 等待1秒检查是否启动失败
        time.sleep(1)
        if process.poll() is not None:
            stdout, stderr = process.communicate()
            print(f"❌ {name} 启动失败:")
            if stdout:
                print(f"stdout: {stdout}")
            if stderr:
                print(f"stderr: {stderr}")
            return None
        
        print(f"✅ {name} 启动成功")
        return process
    except Exception as e:
        print(f"❌ {name} 启动异常: {str(e)}")
        return None

def stop_process(name, process):
    """停止进程"""
    if process is None:
        return
    
    print(f"⏹️  停止 {name}...")
    try:
        if is_windows():
            # Windows 使用 taskkill 终止进程树
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True
            )
        else:
            # Unix/Linux 使用 kill 命令
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        
        process.wait(timeout=5)
        print(f"✅ {name} 已停止")
    except Exception as e:
        print(f"⚠️  停止 {name} 时发生错误: {str(e)}")
        try:
            process.kill()
        except:
            pass

def main():
    """主函数"""
    print("=" * 60)
    print("🚀 智能运维监控助手 - 启动脚本")
    print("=" * 60)
    
    # 获取当前目录
    cwd = os.path.dirname(os.path.abspath(__file__))
    
    # 定义命令
    python = sys.executable
    backend_cmd = [python, "backend.py", "--daemon"]  # 后台模式
    app_cmd = [python, "app.py"]
    
    # 启动进程
    processes = {}
    
    # 1. 启动后台监控服务
    processes["backend"] = start_process("后台监控服务 (backend.py)", backend_cmd, cwd)
    
    if processes["backend"] is None:
        print("❌ 后台监控服务启动失败，退出")
        return
    
    # 等待后台服务初始化
    time.sleep(2)
    
    # 2. 启动可视化界面
    processes["app"] = start_process("可视化界面 (app.py)", app_cmd, cwd)
    
    if processes["app"] is None:
        print("❌ 可视化界面启动失败，停止后台服务")
        stop_process("后台监控服务", processes["backend"])
        return
    
    print("\n" + "=" * 60)
    print("📊 所有服务启动完成！")
    print("=" * 60)
    print("服务列表:")
    print(f"  🖥️  后台监控服务: 运行中")
    print(f"  🌐 可视化界面: http://localhost:8050")
    print("=" * 60)
    print("\n按 Ctrl+C 停止所有服务...")
    
    # 等待用户中断
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n\n" + "=" * 60)
        print("🛑 接收到中断信号，正在停止服务...")
        print("=" * 60)
        
        # 停止所有进程（先停止可视化界面，再停止后台服务）
        stop_process("可视化界面", processes.get("app"))
        stop_process("后台监控服务", processes.get("backend"))
        
        print("\n👋 所有服务已停止")

if __name__ == "__main__":
    main()