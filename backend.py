#!/usr/bin/env python3
"""
运维监控智能代理 - OpenAI 兼容版
完全对标 Full Reference Agent 架构 | 支持所有 OpenAI 格式大模型
支持多服务器集中监控、自动故障分析、监控报表生成
"""
import json
import os
import time
import threading
import psutil
import socket
import subprocess
import requests
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv
from datetime import datetime, timedelta  # 修复：提前导入timedelta
from typing import Dict, List, Optional
from dataclasses import dataclass, asdict
import hashlib

try:
    import docker
    DOCKER_AVAILABLE = True
except ImportError:
    DOCKER_AVAILABLE = False

try:
    import paramiko
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False

# ===================== 全局配置 =====================
load_dotenv(override=True)
WORKDIR = Path.cwd()

# 初始化 OpenAI 兼容客户端（核心！适配所有兼容接口）
client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY", ""),
    base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
)
MODEL = os.getenv("MODEL_NAME", os.getenv("MODEL_NAME", "gpt-3.5-turbo"))

# 运维存储目录
OPS_DIR = WORKDIR / ".ops_monitor"
ALERT_FILE = OPS_DIR / "alerts.json"
MONITOR_INTERVAL = int(os.getenv("MONITOR_INTERVAL", 30))  # 后台监控间隔(秒)
TOKEN_THRESHOLD = int(os.getenv("TOKEN_THRESHOLD", 80000))

# 告警阈值配置（从环境变量读取，默认值兜底）
CPU_THRESHOLD = float(os.getenv("CPU_THRESHOLD", 80))
MEM_THRESHOLD = float(os.getenv("MEM_THRESHOLD", 85))
DISK_THRESHOLD = float(os.getenv("DISK_THRESHOLD", 90))

# 多服务器配置
SERVERS_FILE = OPS_DIR / "servers.json"
MONITOR_DATA_FILE = OPS_DIR / "monitor_data.json"
REPORTS_DIR = OPS_DIR / "reports"

# 创建目录（确保存在）
OPS_DIR.mkdir(exist_ok=True)
REPORTS_DIR.mkdir(exist_ok=True)

@dataclass
class ServerConfig:
    """服务器配置"""
    name: str
    host: str
    port: int = 22
    username: str = "root"
    password: Optional[str] = None
    ssh_key_path: Optional[str] = None
    description: str = ""

@dataclass
class MonitorData:
    """监控数据"""
    timestamp: str
    server_name: str
    cpu_usage: float
    mem_usage: float
    disk_usage: float
    docker_containers: int
    active_alerts: int
    top_processes: List[Dict]

class MultiServerMonitor:
    """多服务器集中监控"""
    
    def __init__(self):
        self.servers: List[ServerConfig] = []
        self.monitor_history: List[MonitorData] = []
        self._load_servers()
        self._load_monitor_data()
    
    def _load_servers(self):
        """加载服务器配置"""
        if SERVERS_FILE.exists():
            try:
                data = json.loads(SERVERS_FILE.read_text(encoding='utf-8'))
                self.servers = [ServerConfig(**s) for s in data]
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.servers = []
    
    def _save_servers(self):
        """保存服务器配置"""
        SERVERS_FILE.write_text(json.dumps([asdict(s) for s in self.servers], indent=2, ensure_ascii=False), encoding='utf-8')
    
    def _load_monitor_data(self):
        """加载历史监控数据"""
        if MONITOR_DATA_FILE.exists():
            try:
                data = json.loads(MONITOR_DATA_FILE.read_text(encoding='utf-8'))
                self.monitor_history = [MonitorData(**d) for d in data]
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
                self.monitor_history = []
    
    def _save_monitor_data(self):
        """保存监控数据（只保留最近1000条）"""
        data = [asdict(d) for d in self.monitor_history[-1000:]]
        MONITOR_DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    
    def add_server(self, name: str, host: str, port: int = 22, 
                   username: str = "root", password: str = "", 
                   ssh_key_path: str = "", description: str = "") -> str:
        """添加服务器"""
        server = ServerConfig(
            name=name, 
            host=host, 
            port=port, 
            username=username, 
            password=password if password else None,
            ssh_key_path=ssh_key_path if ssh_key_path else None,
            description=description
        )
        self.servers.append(server)
        self._save_servers()
        return f"✅ 服务器 {name} 添加成功"
    
    def remove_server(self, name: str) -> str:
        """移除服务器"""
        original_count = len(self.servers)
        self.servers = [s for s in self.servers if s.name != name]
        if len(self.servers) < original_count:
            self._save_servers()
            return f"✅ 服务器 {name} 已移除"
        return f"❌ 服务器 {name} 不存在"
    
    def list_servers(self) -> List[Dict]:
        """列出所有服务器"""
        return [asdict(s) for s in self.servers]
    
    def collect_all_servers_data(self) -> Dict[str, Dict]:
        """收集所有服务器监控数据"""
        results = {}
        for server in self.servers:
            try:
                if server.host in ("localhost", "127.0.0.1"):
                    data = self._collect_local_data()
                else:
                    data = self._collect_remote_data(server)
                results[server.name] = data
            except Exception as e:
                results[server.name] = {"error": str(e)}
        return results
    
    def _collect_local_data(self) -> Dict:
        """收集本地服务器数据"""
        status = get_system_status()
        docker_data = get_docker_containers()
        top_procs = get_top_processes()
        
        return {
            "cpu_usage": status["cpu_usage"],
            "mem_usage": status["mem_usage"],
            "disk_usage": status["disk_usage"],
            "docker_containers": docker_data.get("total", 0),
            "top_processes": top_procs,
            "timestamp": datetime.now().isoformat()
        }
    
    def _collect_remote_data(self, server: ServerConfig) -> Dict:
        """收集远程服务器数据（通过SSH）"""
        if not PARAMIKO_AVAILABLE:
            return {"error": "paramiko模块未安装，请运行: pip install paramiko"}
        
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            
            # 建立SSH连接
            connect_kwargs = {
                "hostname": server.host,
                "port": server.port,
                "username": server.username,
                "timeout": 10
            }
            if server.ssh_key_path:
                connect_kwargs["key_filename"] = server.ssh_key_path
            elif server.password:
                connect_kwargs["password"] = server.password
            else:
                return {"error": "远程服务器需要SSH密钥或密码认证"}
            
            ssh.connect(**connect_kwargs)
            
            # 执行远程监控命令
            commands = {
                "cpu": "top -bn1 | grep -E '^%?Cpu|^CPU' | head -1 | awk '{print $2}' | cut -d'%' -f1 | sed 's/^us,//'",
                "mem": "free | grep Mem | awk '{print ($3/$2) * 100.0}'",
                "disk": "df -h / | awk 'NR==2 {print $5}' | cut -d'%' -f1",
                "docker": "docker ps -a --format '{{.Names}}' 2>/dev/null | wc -l",
                # 补充远程top进程采集
                "top_cpu": "ps -eo pcpu,pid,cmd | sort -k 1 -r | head -5 | awk 'NR>1 {print $1\",\"$2\",\"$3}'"
            }
            
            results = {}
            for key, cmd in commands.items():
                stdin, stdout, stderr = ssh.exec_command(cmd)
                output = stdout.read().decode().strip()
                error = stderr.read().decode().strip()
                if error and "not found" in error and key != "docker":
                    results[key] = 0.0
                elif key == "top_cpu":
                    results[key] = output
                else:
                    results[key] = float(output) if output.replace('.', '').isdigit() else 0.0
            
            # 解析远程top进程
            top_processes = {"top_cpu": [], "top_memory": []}
            if results.get("top_cpu"):
                for line in results["top_cpu"].split('\n'):
                    if line.strip():
                        parts = line.split(',', 2)
                        if len(parts) >= 3:
                            top_processes["top_cpu"].append({
                                "cpu_percent": float(parts[0].strip()),
                                "pid": int(parts[1].strip()),
                                "cmd": parts[2].strip()
                            })
            
            ssh.close()
            
            return {
                "cpu_usage": results.get("cpu", 0.0),
                "mem_usage": results.get("mem", 0.0),
                "disk_usage": results.get("disk", 0.0),
                "docker_containers": int(results.get("docker", 0)),
                "top_processes": top_processes,
                "timestamp": datetime.now().isoformat()
            }
        except Exception as e:
            return {"error": f"SSH连接/执行失败: {str(e)}"}
    
    def _count_server_alerts(self, server_name: str) -> int:
        """统计服务器当前活跃告警数"""
        if not ALERT_FILE.exists():
            return 0
        try:
            alerts = json.loads(ALERT_FILE.read_text(encoding='utf-8'))
            # 只统计最近1小时内的告警
            one_hour_ago = time.time() - 3600
            count = 0
            for alert in alerts:
                alert_time = time.mktime(time.strptime(alert["time"]))
                if alert_time >= one_hour_ago and server_name in alert.get("msg", ""):
                    count += 1
            return count
        except:
            return 0
    
    def save_monitor_snapshot(self):
        """保存监控快照（包含告警计数）"""
        all_data = self.collect_all_servers_data()
        for server_name, data in all_data.items():
            if "error" not in data:
                monitor_data = MonitorData(
                    timestamp=data["timestamp"],
                    server_name=server_name,
                    cpu_usage=float(data["cpu_usage"]),
                    mem_usage=float(data["mem_usage"]),
                    disk_usage=float(data["disk_usage"]),
                    docker_containers=int(data["docker_containers"]),
                    active_alerts=self._count_server_alerts(server_name),
                    top_processes=data.get("top_processes", {}).get("top_cpu", [])
                )
                self.monitor_history.append(monitor_data)
        self._save_monitor_data()

class FaultAnalyzer:
    """故障分析器"""
    
    def __init__(self):
        self.client = client
    
    def analyze_fault(self, server_name: str, monitor_data: Dict, 
                     alerts: List[Dict]) -> str:
        """使用大模型分析故障原因"""
        if not monitor_data or "error" in monitor_data:
            return f"❌ 无法分析：服务器 {server_name} 数据采集失败"
        
        prompt = f"""
        ### 服务器故障分析任务
        服务器名称：{server_name}
        监控数据：
        - CPU使用率：{monitor_data.get('cpu_usage', 0)}%
        - 内存使用率：{monitor_data.get('mem_usage', 0)}%
        - 磁盘使用率：{monitor_data.get('disk_usage', 0)}%
        - Docker容器数：{monitor_data.get('docker_containers', 0)}
        
        最近5条告警记录：
        {json.dumps(alerts[-5:], ensure_ascii=False, indent=2) if alerts else "无"}
        
        请按照以下结构输出分析结果：
        1. 可能的故障原因（分点说明，基于监控数据和告警）
        2. 紧急程度评估（高/中/低，并说明理由）
        3. 建议的解决方案（具体可执行步骤）
        4. 预防措施（长期优化建议）
        """
        
        try:
            response = self.client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=1,
                max_tokens=1000
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            return f"故障分析失败：{str(e)}"

class ReportGenerator:
    """监控报表生成器"""
    
    def __init__(self, monitor: MultiServerMonitor):
        self.monitor = monitor
    
    def generate_daily_report(self, date: str = None) -> str:
        """生成日报表"""
        if not date:
            date = datetime.now().strftime("%Y-%m-%d")
        
        report_data = {
            "date": date,
            "generated_at": datetime.now().isoformat(),
            "servers": {},
            "summary": {
                "total_servers": len(self.monitor.servers),
                "total_alerts": 0,
                "avg_cpu": 0.0,
                "avg_mem": 0.0,
                "avg_disk": 0.0,
                "problem_servers": []  # 存在阈值超限的服务器
            }
        }
        
        # 过滤当天的数据
        daily_data = [d for d in self.monitor.monitor_history 
                     if d.timestamp.startswith(date)]
        
        # 统计每个服务器数据
        total_cpu = 0.0
        total_mem = 0.0
        total_disk = 0.0
        data_points = 0
        
        for server in self.monitor.servers:
            server_data = [d for d in daily_data if d.server_name == server.name]
            if server_data:
                avg_cpu = sum(d.cpu_usage for d in server_data) / len(server_data)
                avg_mem = sum(d.mem_usage for d in server_data) / len(server_data)
                avg_disk = sum(d.disk_usage for d in server_data) / len(server_data)
                max_cpu = max(d.cpu_usage for d in server_data)
                max_mem = max(d.mem_usage for d in server_data)
                total_alerts = sum(d.active_alerts for d in server_data)
                
                report_data["servers"][server.name] = {
                    "avg_cpu": round(avg_cpu, 2),
                    "avg_mem": round(avg_mem, 2),
                    "avg_disk": round(avg_disk, 2),
                    "max_cpu": round(max_cpu, 2),
                    "max_mem": round(max_mem, 2),
                    "total_alerts": total_alerts,
                    "data_points": len(server_data)
                }
                
                # 统计汇总
                total_cpu += avg_cpu
                total_mem += avg_mem
                total_disk += avg_disk
                data_points += 1
                
                # 标记有问题的服务器
                if avg_cpu > CPU_THRESHOLD or avg_mem > MEM_THRESHOLD or avg_disk > DISK_THRESHOLD:
                    report_data["summary"]["problem_servers"].append(server.name)
        
        # 计算整体平均值
        if data_points > 0:
            report_data["summary"]["avg_cpu"] = round(total_cpu / data_points, 2)
            report_data["summary"]["avg_mem"] = round(total_mem / data_points, 2)
            report_data["summary"]["avg_disk"] = round(total_disk / data_points, 2)
        
        # 统计总告警数
        if ALERT_FILE.exists():
            try:
                alerts = json.loads(ALERT_FILE.read_text(encoding='utf-8'))
                report_data["summary"]["total_alerts"] = len([a for a in alerts if a["time"].split()[0] == date])
            except:
                report_data["summary"]["total_alerts"] = 0
        
        # 保存报表
        report_file = REPORTS_DIR / f"daily_report_{date}.json"
        report_file.write_text(json.dumps(report_data, indent=2, ensure_ascii=False), encoding='utf-8')
        
        return f"✅ 日报表已生成：{report_file}\n⚠️ 异常服务器：{', '.join(report_data['summary']['problem_servers']) if report_data['summary']['problem_servers'] else '无'}"
    
    def generate_weekly_report(self) -> str:
        """生成周报表（本周一至当天）"""
        today = datetime.now()
        week_start = (today - timedelta(days=today.weekday())).strftime("%Y-%m-%d")
        week_end = today.strftime("%Y-%m-%d")
        
        report_data = {
            "period": f"{week_start} 至 {week_end}",
            "generated_at": datetime.now().isoformat(),
            "servers": {},
            "summary": {
                "total_servers": len(self.monitor.servers),
                "total_alerts": 0,
                "avg_cpu": 0.0,
                "avg_mem": 0.0,
                "peak_cpu": 0.0,
                "peak_mem": 0.0,
                "problem_servers": []
            }
        }
        
        # 获取一周的数据
        week_data = [d for d in self.monitor.monitor_history 
                    if week_start <= d.timestamp.split('T')[0] <= week_end]
        
        total_cpu = 0.0
        total_mem = 0.0
        peak_cpu = 0.0
        peak_mem = 0.0
        data_points = 0
        
        for server in self.monitor.servers:
            server_data = [d for d in week_data if d.server_name == server.name]
            if server_data:
                avg_cpu = sum(d.cpu_usage for d in server_data) / len(server_data)
                avg_mem = sum(d.mem_usage for d in server_data) / len(server_data)
                max_cpu = max(d.cpu_usage for d in server_data)
                max_mem = max(d.mem_usage for d in server_data)
                total_alerts = sum(d.active_alerts for d in server_data)
                
                report_data["servers"][server.name] = {
                    "avg_cpu": round(avg_cpu, 2),
                    "avg_mem": round(avg_mem, 2),
                    "peak_cpu": round(max_cpu, 2),
                    "peak_mem": round(max_mem, 2),
                    "total_alerts": total_alerts,
                    "data_points": len(server_data)
                }
                
                # 汇总统计
                total_cpu += avg_cpu
                total_mem += avg_mem
                peak_cpu = max(peak_cpu, max_cpu)
                peak_mem = max(peak_mem, max_mem)
                data_points += 1
                
                # 标记异常服务器
                if avg_cpu > CPU_THRESHOLD or avg_mem > MEM_THRESHOLD:
                    report_data["summary"]["problem_servers"].append(server.name)
        
        # 计算整体汇总
        if data_points > 0:
            report_data["summary"]["avg_cpu"] = round(total_cpu / data_points, 2)
            report_data["summary"]["avg_mem"] = round(total_mem / data_points, 2)
        report_data["summary"]["peak_cpu"] = round(peak_cpu, 2)
        report_data["summary"]["peak_mem"] = round(peak_mem, 2)
        
        # 统计本周总告警
        if ALERT_FILE.exists():
            try:
                alerts = json.loads(ALERT_FILE.read_text(encoding='utf-8'))
                report_data["summary"]["total_alerts"] = len([
                    a for a in alerts 
                    if week_start <= time.strftime("%Y-%m-%d", time.strptime(a["time"])) <= week_end
                ])
            except:
                report_data["summary"]["total_alerts"] = 0
        
        # 保存周报表
        report_file = REPORTS_DIR / f"weekly_report_{week_start}.json"
        report_file.write_text(json.dumps(report_data, indent=2, ensure_ascii=False), encoding='utf-8')
        
        return f"✅ 周报表已生成：{report_file}\n⚠️ 本周异常服务器：{', '.join(report_data['summary']['problem_servers']) if report_data['summary']['problem_servers'] else '无'}"

# ===================== 基础运维工具 =====================
def get_system_status() -> dict:
    """获取系统核心指标（CPU/内存/磁盘）"""
    import platform
    system = platform.system()
    
    # 适配不同系统的磁盘路径
    if system == "Windows":
        disk_path = "C:\\"
    elif system == "Darwin":  # macOS
        disk_path = "/"
    else:  # Linux/Unix
        disk_path = "/"
    
    try:
        disk_usage = psutil.disk_usage(disk_path).percent
    except:
        disk_usage = 0.0
    
    return {
        "cpu_usage": psutil.cpu_percent(interval=1),
        "mem_usage": psutil.virtual_memory().percent,
        "disk_usage": disk_usage,
        "boot_time": time.ctime(psutil.boot_time()),
        "system": system,
        "timestamp": datetime.now().isoformat()
    }

def get_service_status(service: str = "nginx") -> str:
    """检查系统服务状态（仅Linux）"""
    import platform
    if platform.system() != "Linux":
        return f"❌ 仅Linux系统支持服务状态检查"
    
    try:
        result = subprocess.run(
            ["systemctl", "is-active", service],
            capture_output=True,
            text=True,
            timeout=5
        )
        status = result.stdout.strip()
        if result.returncode != 0:
            return f"Service {service}: not found/inactive (code: {result.returncode})"
        return f"Service {service}: {status}"
    except subprocess.TimeoutExpired:
        return f"Service {service}: 检查超时"
    except Exception as e:
        return f"无法检查服务 {service}: {str(e)}"

def read_system_log(lines: int = 20) -> str:
    """读取系统最新日志（仅Linux）"""
    import platform
    if platform.system() != "Linux":
        return "❌ 仅Linux系统支持读取系统日志"
    
    log_files = ["/var/log/syslog", "/var/log/messages"]
    log_content = ""
    
    for log_file in log_files:
        if Path(log_file).exists():
            try:
                result = subprocess.run(
                    ["tail", "-n", str(lines), log_file],
                    capture_output=True,
                    text=True,
                    timeout=5
                )
                log_content = result.stdout
                break
            except:
                continue
    
    return log_content if log_content else "日志读取失败或日志文件不存在"

def list_alerts() -> str:
    """查看历史告警"""
    if not ALERT_FILE.exists():
        return "📄 无告警记录"
    
    try:
        alerts = json.loads(ALERT_FILE.read_text(encoding='utf-8'))
        if not alerts:
            return "📄 无告警记录"
        
        # 格式化输出告警
        alert_lines = ["📄 历史告警记录（最近50条）："]
        for idx, alert in enumerate(reversed(alerts), 1):
            alert_lines.append(f"{idx}. [{alert['time']}] [{alert['type']}] {alert['msg']}")
        
        return "\n".join(alert_lines)
    except:
        return "❌ 告警记录读取失败"

def get_docker_containers() -> dict:
    """获取Docker容器状态"""
    if not DOCKER_AVAILABLE:
        return {"error": "Docker模块未安装，请运行: pip install docker"}
    
    try:
        client = docker.from_env()
        containers = client.containers.list(all=True)
        
        container_list = []
        for container in containers:
            container_info = {
                "name": container.name,
                "status": container.status,
                "image": container.image.tags[0] if container.image.tags else str(container.image.id)[:12],
                "id": container.id[:12],
                "created": container.attrs["Created"]
            }
            container_list.append(container_info)
        
        return {
            "total": len(containers),
            "running": len([c for c in containers if c.status == "running"]),
            "containers": container_list
        }
    except Exception as e:
        return {"error": f"Docker连接失败: {str(e)}"}

def check_port_status(port: int = 80, host: str = "127.0.0.1") -> dict:
    """检查指定端口状态"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2)
        result = sock.connect_ex((host, port))
        sock.close()
        
        is_open = result == 0
        return {
            "host": host,
            "port": port,
            "status": "open" if is_open else "closed",
            "listening": is_open,
            "timestamp": datetime.now().isoformat()
        }
    except ValueError:
        return {"error": "端口号必须是整数"}
    except Exception as e:
        return {
            "host": host,
            "port": port,
            "status": "error",
            "error": str(e)
        }

def get_top_processes(limit: int = 5) -> dict:
    """获取CPU和内存占用最高的进程"""
    processes = []
    
    # 遍历所有进程，收集信息
    for proc in psutil.process_iter(['pid', 'name', 'memory_percent', 'memory_info']):
        try:
            proc_info = proc.info
            # 获取实时CPU使用率（短间隔采样）
            proc_info['cpu_percent'] = proc.cpu_percent(interval=0.1)
            proc_info['memory_mb'] = round(proc_info['memory_info'].rss / 1024 / 1024, 2)
            # 过滤掉空值和系统进程
            if proc_info['cpu_percent'] is not None and proc_info['memory_percent'] is not None:
                processes.append(proc_info)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    
    # 按CPU和内存排序
    cpu_sorted = sorted(processes, key=lambda x: x['cpu_percent'] or 0, reverse=True)[:limit]
    mem_sorted = sorted(processes, key=lambda x: x['memory_percent'] or 0, reverse=True)[:limit]
    
    # 格式化输出
    def format_procs(proc_list):
        return [
            {
                "pid": p["pid"],
                "name": p["name"],
                "cpu_percent": round(p["cpu_percent"], 2),
                "memory_percent": round(p["memory_percent"], 2),
                "memory_mb": p["memory_mb"]
            }
            for p in proc_list
        ]
    
    return {
        "top_cpu": format_procs(cpu_sorted),
        "top_memory": format_procs(mem_sorted)
    }

# ===================== 告警模块 =====================
def save_alert(alert_type: str, msg: str):
    """保存告警到文件"""
    alerts = []
    if ALERT_FILE.exists():
        try:
            alerts = json.loads(ALERT_FILE.read_text(encoding='utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError):
            alerts = []
    
    # 追加新告警（保留最近50条）
    alerts.append({
        "time": time.ctime(),
        "type": alert_type,
        "msg": msg,
        "timestamp": datetime.now().isoformat()
    })
    ALERT_FILE.write_text(json.dumps(alerts[-50:], indent=2, ensure_ascii=False), encoding='utf-8')

def send_alert(alert_type: str, msg: str):
    """发送告警（保存+打印）"""
    save_alert(alert_type, msg)
    print(f"\n🚨 【{alert_type}告警】{time.ctime()}：{msg}\n")

# ===================== 后台定时监控 =====================

# 1. 全局变量初始化（放在函数外部，最先定义）
bg_monitor_running = True

def monitor_worker():
    """后台监控线程"""
    # 2. 在函数内使用全局变量前，先声明global（如果要修改全局变量）
    global bg_monitor_running
    while bg_monitor_running:
        try:
            # 本地监控
            local_status = get_system_status()
            if local_status["cpu_usage"] > CPU_THRESHOLD:
                send_alert("CPU", f"本地服务器CPU使用率过高：{local_status['cpu_usage']}% (阈值：{CPU_THRESHOLD}%)")
            if local_status["mem_usage"] > MEM_THRESHOLD:
                send_alert("内存", f"本地服务器内存使用率过高：{local_status['mem_usage']}% (阈值：{MEM_THRESHOLD}%)")
            if local_status["disk_usage"] > DISK_THRESHOLD:
                send_alert("磁盘", f"本地服务器磁盘使用率过高：{local_status['disk_usage']}% (阈值：{DISK_THRESHOLD}%)")
            
            # 保存所有服务器监控快照
            multi_server_monitor.save_monitor_snapshot()
            
        except Exception as e:
            send_alert("监控异常", f"后台监控任务执行失败：{str(e)}")
        
        # 等待监控间隔
        time.sleep(MONITOR_INTERVAL)

def start_background_monitor():
    """启动后台监控"""
    # 3. 声明global后再修改变量
    global bg_monitor_running
    if not bg_monitor_running:
        bg_monitor_running = True
    
    # 启动守护线程
    monitor_thread = threading.Thread(target=monitor_worker, daemon=True)
    monitor_thread.start()
    return "✅ 后台监控已启动（间隔：{}秒）".format(MONITOR_INTERVAL)

def stop_background_monitor():
    """停止后台监控"""
    # 4. 核心修复：先声明global，再修改变量（原代码顺序颠倒）
    global bg_monitor_running
    bg_monitor_running = False
    return "✅ 后台监控已停止"

# ===================== 上下文压缩 =====================
def count_tokens(messages):
    """简单估算token数（1token≈4字符）"""
    return sum(len(str(m.get("content", ""))) // 4 for m in messages)

def auto_compact(messages):
    """自动压缩上下文（超过阈值时生成摘要）"""
    if count_tokens(messages) < TOKEN_THRESHOLD:
        return messages
    
    try:
        # 生成上下文摘要
        summary_prompt = {
            "role": "user",
            "content": "请简洁总结以下运维监控对话的核心信息（保留关键监控数据、告警、操作指令）：\n" + 
                       json.dumps([m for m in messages if m["role"] in ("user", "assistant")], ensure_ascii=False)
        }
        summary = client.chat.completions.create(
            model=MODEL,
            messages=[summary_prompt],
            temperature=0.1,
            max_tokens=500
        ).choices[0].message.content
        
        # 替换为摘要
        return [
            {"role": "system", "content": f"运维监控对话历史摘要：{summary}"},
            {"role": "system", "content": "请基于上述摘要继续处理用户请求，如需详细数据可重新采集"}
        ]
    except:
        # 压缩失败时保留最后10条消息
        return messages[-10:]

# ===================== OpenAI 工具定义 =====================
OPS_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_system_status",
            "description": "获取本地服务器CPU、内存、磁盘使用率等核心指标",
            "parameters": {}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_service_status",
            "description": "检查Linux系统服务状态（如nginx、mysql）",
            "parameters": {
                "type": "object",
                "properties": {
                    "service": {"type": "string", "description": "服务名，如nginx、mysql、docker"}
                },
                "required": ["service"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_system_log",
            "description": "读取Linux系统最新日志（默认20行）",
            "parameters": {}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_alerts",
            "description": "查看历史告警记录",
            "parameters": {}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_docker_containers",
            "description": "获取所有Docker容器状态，包括名称、状态、镜像等信息",
            "parameters": {}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "check_port_status",
            "description": "检查指定端口是否开放和监听",
            "parameters": {
                "type": "object",
                "properties": {
                    "port": {"type": "integer", "description": "端口号，如80、443、3000等"},
                    "host": {"type": "string", "description": "主机地址，默认127.0.0.1"}
                },
                "required": ["port"],
                "optional": ["host"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_top_processes",
            "description": "获取CPU和内存占用最高的前5个进程信息",
            "parameters": {}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "add_server",
            "description": "添加要监控的远程服务器",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "服务器名称（唯一标识）"},
                    "host": {"type": "string", "description": "服务器IP地址或域名"},
                    "port": {"type": "integer", "description": "SSH端口，默认22"},
                    "username": {"type": "string", "description": "SSH用户名，默认root"},
                    "password": {"type": "string", "description": "SSH密码（可选，优先使用密钥）"},
                    "ssh_key_path": {"type": "string", "description": "SSH密钥路径（可选）"},
                    "description": {"type": "string", "description": "服务器描述（可选）"}
                },
                "required": ["name", "host"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "remove_server",
            "description": "移除监控的服务器",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "服务器名称"}
                },
                "required": ["name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_servers",
            "description": "列出所有已配置的监控服务器",
            "parameters": {}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_all_servers_status",
            "description": "获取所有已配置服务器的实时监控状态",
            "parameters": {}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_fault",
            "description": "使用AI分析指定服务器的故障原因和解决方案",
            "parameters": {
                "type": "object",
                "properties": {
                    "server_name": {"type": "string", "description": "服务器名称"}
                },
                "required": ["server_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_daily_report",
            "description": "生成指定日期的监控日报表，不指定日期则生成当天",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "日期，格式YYYY-MM-DD"}
                },
                "optional": ["date"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_weekly_report",
            "description": "生成本周的监控周报表",
            "parameters": {}
        }
    }
]

# ===================== 工具调度 =====================
def dispatch_ops_tool(tool_name: str, args: dict = None):
    """调度运维工具执行"""
    if args is None:
        args = {}
    
    # 工具映射表
    tool_map = {
        "get_system_status": get_system_status,
        "get_service_status": lambda: get_service_status(**args),
        "read_system_log": read_system_log,
        "list_alerts": list_alerts,
        "get_docker_containers": get_docker_containers,
        "check_port_status": lambda: check_port_status(**args),
        "get_top_processes": get_top_processes,
        "add_server": lambda: multi_server_monitor.add_server(**args),
        "remove_server": lambda: multi_server_monitor.remove_server(**args),
        "list_servers": lambda: multi_server_monitor.list_servers(),
        "get_all_servers_status": lambda: multi_server_monitor.collect_all_servers_data(),
        "analyze_fault": lambda: fault_analyzer.analyze_fault(
            server_name=args.get("server_name"),
            monitor_data=multi_server_monitor.collect_all_servers_data().get(args.get("server_name"), {}),
            alerts=json.loads(ALERT_FILE.read_text(encoding='utf-8')) if ALERT_FILE.exists() else []
        ),
        "generate_daily_report": lambda: report_generator.generate_daily_report(args.get("date")),
        "generate_weekly_report": lambda: report_generator.generate_weekly_report()
    }
    
    try:
        if tool_name not in tool_map:
            return f"❌ 未知工具：{tool_name}"
        return tool_map[tool_name]()
    except Exception as e:
        return f"❌ 工具执行失败：{str(e)}"

# ===================== 核心 Agent 循环 =====================
def monitor_loop(messages):
    """Agent核心处理循环"""
    # 自动压缩上下文
    messages = auto_compact(messages)
    
    # OpenAI兼容调用
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=OPS_TOOLS,
            tool_choice="auto",
            temperature=0.1
        )
    except Exception as e:
        messages.append({"role": "assistant", "content": f"❌ AI调用失败：{str(e)}"})
        return messages
    
    resp_msg = response.choices[0].message
    messages.append(resp_msg.model_dump())
    
    # 处理工具调用
    if resp_msg.tool_calls:
        for tool_call in resp_msg.tool_calls:
            tool_name = tool_call.function.name
            try:
                tool_args = json.loads(tool_call.function.arguments) if tool_call.function.arguments else {}
            except json.JSONDecodeError:
                tool_args = {}
            
            # 执行工具
            tool_result = dispatch_ops_tool(tool_name, tool_args)
            
            # 将工具结果追加到对话历史
            messages.append({
                "role": "tool",
                "content": f"工具执行结果（{tool_name}）：\n{json.dumps(tool_result, ensure_ascii=False, indent=2)}"
            })
        
        # 再次调用AI处理工具结果
        try:
            follow_up_response = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                temperature=0.1
            )
            messages.append({
                "role": "assistant",
                "content": follow_up_response.choices[0].message.content
            })
        except Exception as e:
            messages.append({"role": "assistant", "content": f"❌ 处理工具结果失败：{str(e)}"})
    else:
        # 直接回复
        messages.append({"role": "assistant", "content": resp_msg.content})
    
    return messages

# ===================== 运维专用 REPL =====================
# ===================== 全局实例初始化 =====================
# 初始化全局监控实例（供 app.py 和命令行使用）
multi_server_monitor = MultiServerMonitor()
fault_analyzer = FaultAnalyzer()
report_generator = ReportGenerator(multi_server_monitor)

def ops_repl():
    """交互式运维监控终端"""
    # 使用全局实例
    global multi_server_monitor, fault_analyzer, report_generator
    
    # 初始化对话历史
    messages = [
        {"role": "system", "content": """你是专业的运维监控助手，负责：
1. 服务器监控（CPU/内存/磁盘/Docker/端口）
2. 故障排查和AI分析
3. 告警处理和报表生成
4. 多服务器集中管理

请使用提供的工具完成用户请求，输出清晰、专业的运维建议。"""},
    ]
    
    # 启动后台监控
    start_background_monitor()
    
    # 欢迎信息
    print("="*60)
    print("🚀 OpenAI 兼容版 运维监控 Agent 已启动！")
    print("📋 快捷命令：")
    print("  /status - 查看本地服务器状态")
    print("  /alerts - 查看历史告警")
    print("  /servers - 列出所有监控服务器")
    print("  /exit - 退出监控")
    print("="*60)
    
    # 主循环
    while True:
        try:
            user_input = input("\n💻 请输入指令：").strip()
            if not user_input:
                continue
            
            # 处理快捷命令
            if user_input == "/exit":
                stop_background_monitor()
                print("👋 退出运维监控Agent，后台监控已停止")
                break
            elif user_input == "/status":
                print("\n📊 本地服务器状态：")
                print(json.dumps(get_system_status(), indent=2, ensure_ascii=False))
                continue
            elif user_input == "/alerts":
                print("\n" + list_alerts())
                continue
            elif user_input == "/servers":
                servers = multi_server_monitor.list_servers()
                print("\n🖥️  已配置服务器：")
                print(json.dumps(servers, indent=2, ensure_ascii=False) if servers else "暂无配置服务器")
                continue
            
            # 普通指令处理
            messages.append({"role": "user", "content": user_input})
            messages = monitor_loop(messages)
            
            # 输出助手回复
            assistant_msgs = [m for m in messages if m["role"] == "assistant"]
            if assistant_msgs:
                last_response = assistant_msgs[-1]["content"]
                print(f"\n🤖 运维助手回复：\n{last_response}")
        
        except KeyboardInterrupt:
            stop_background_monitor()
            print("\n\n👋 接收到中断信号，退出监控")
            break
        except Exception as e:
            print(f"\n❌ 执行出错：{str(e)}")

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--daemon":
        # 后台模式：只启动监控线程，不进入交互模式
        start_background_monitor()
        print("🚀 后台监控服务已启动")
        # 保持进程运行
        try:
            while True:
                time.sleep(60)
        except KeyboardInterrupt:
            stop_background_monitor()
            print("\n👋 后台监控服务已停止")
    else:
        ops_repl()