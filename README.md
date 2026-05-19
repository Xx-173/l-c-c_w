# 智能运维监控助手

一个基于 Python 的智能运维监控系统，支持多服务器集中监控、自动故障分析和可视化展示。

## ✨ 功能特性

### 📊 实时监控
- CPU、内存、磁盘使用率实时监控
- 进程资源占用分析（Top CPU/Memory）
- Docker 容器监控
- 多服务器集中管理

### 🧠 AI 故障分析
- 集成 Kimi 大模型进行智能故障诊断
- 自动分析监控数据和告警信息
- 生成详细的故障分析报告
- 提供解决方案和预防措施

### 📈 可视化仪表盘
- 实时数据仪表盘展示
- 资源使用趋势图表
- 告警历史和统计
- 响应式设计，支持深色主题

### 🚨 告警系统
- 自定义阈值告警
- 多级别告警（高/中/低）
- 告警历史记录
- 告警统计分析

### 📋 报表生成
- 日报/周报自动生成
- 监控数据汇总报告
- 支持导出为文本格式

## 🛠️ 技术栈

| 组件 | 技术 | 说明 |
|------|------|------|
| 后端框架 | Python 3.10+ | 核心监控逻辑 |
| 可视化 | Dash + Bootstrap | Web 界面 |
| 图表库 | Plotly | 数据可视化 |
| 系统监控 | psutil | 系统资源采集 |
| 大模型 | Kimi API | 故障分析 |
| 数据存储 | JSON 文件 | 轻量级持久化 |

## 📁 项目结构

```
yunwei/
├── backend.py          # 核心运维监控模块
├── app.py              # Dash 可视化界面
├── start.py            # 启动脚本
├── .env                # 环境配置文件
├── requirements.txt    # 依赖清单
└── .ops_monitor/       # 数据存储目录
    ├── servers.json    # 服务器配置
    ├── alerts.json     # 告警记录
    ├── monitor_data.json  # 监控数据
    └── reports/        # 报表目录
```

## 🔧 安装与配置

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置环境变量

编辑 `.env` 文件：

```env
# 大模型接口配置
OPENAI_API_KEY=your-api-key
OPENAI_BASE_URL=https://api.moonshot.cn/v1
MODEL_NAME=kimi-8b

# 运维监控阈值（百分比）
CPU_THRESHOLD=80
MEM_THRESHOLD=85
DISK_THRESHOLD=90
```

### 3. 启动服务

**方式一：使用启动脚本（推荐）**

```bash
python start.py
```

**方式二：手动启动**

```bash
# 启动后台监控服务（后台模式）
python backend.py --daemon

# 启动可视化界面
python app.py
```

## 🌐 访问方式

| 服务 | 地址 | 说明 |
|------|------|------|
| 可视化界面 | http://localhost:8050 | 监控仪表盘 |
| 交互式终端 | python backend.py | 命令行管理 |

## 📖 使用指南

### 可视化界面

1. **实时监控仪表盘**：展示 CPU、内存、磁盘实时使用率
2. **资源趋势图表**：查看历史资源使用趋势
3. **AI 故障分析**：选择服务器进行智能故障诊断
4. **告警管理**：查看告警历史和统计
5. **服务器管理**：添加/删除监控服务器
6. **Top 进程**：查看资源占用最高的进程
7. **报表中心**：生成日报/周报

### 命令行操作

启动交互式终端：

```bash
python backend.py
```

支持的命令：

| 命令 | 说明 |
|------|------|
| `/status` | 查看本地服务器状态 |
| `/alerts` | 查看历史告警 |
| `/servers` | 列出所有监控服务器 |
| `/addserver` | 添加新服务器 |
| `/delserver` | 删除服务器 |
| `/analyze` | AI 故障分析 |
| `/report` | 生成监控报表 |
| `/exit` | 退出监控 |

### API 接口

#### 获取监控数据

```python
from backend import multi_server_monitor, get_system_status

# 获取本地系统状态
status = get_system_status()
# 返回: {"cpu_usage": 25.5, "mem_usage": 78.2, "disk_usage": 60.5, ...}

# 获取所有服务器数据
all_data = multi_server_monitor.collect_all_servers_data()
```

#### AI 故障分析

```python
from backend import FaultAnalyzer

analyzer = FaultAnalyzer()
result = analyzer.analyze_fault(
    server_name="主机",
    monitor_data=status,
    alerts=[]
)
```

## ⚙️ 配置说明

### 监控阈值

在 `.env` 文件中配置：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| CPU_THRESHOLD | 80 | CPU 告警阈值（%） |
| MEM_THRESHOLD | 85 | 内存告警阈值（%） |
| DISK_THRESHOLD | 90 | 磁盘告警阈值（%） |

### 监控间隔

在 `backend.py` 中配置：

```python
MONITOR_INTERVAL = 10  # 监控间隔（秒）
MAX_HISTORY_HOURS = 24  # 历史数据保留时间（小时）
```

## 🤝 贡献指南

欢迎提交 Issue 和 Pull Request！

## 📄 许可证

MIT License

## 🆘 常见问题

### Q1: 可视化界面数据不更新？

A: 请检查：
- 后台监控服务是否正常运行
- 浏览器缓存，尝试 Ctrl+F5 强制刷新
- 监控数据文件是否有更新（`.ops_monitor/monitor_data.json`）

### Q2: AI 故障分析失败？

A: 请检查：
- API Key 是否有效
- 网络连接是否正常
- 模型名称是否正确（`kimi-8b` 或 `kimi-2b`）

### Q3: 如何添加远程服务器？

A: 在可视化界面的"服务器管理"模块添加，或使用命令行：
```
/addserver
```

### Q4: 服务启动失败？

A: 请检查：
- 依赖是否安装完整
- 端口 8050 是否被占用
- 配置文件格式是否正确

---

**版本**: v1.0  
**作者**: 智能运维团队  
**日期**: 2026年