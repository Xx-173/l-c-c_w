#!/usr/bin/env python3
"""
运维监控智能代理 - 可视化界面
基于 Dash + Bootstrap 构建的现代化运维监控仪表盘
"""
import json
import os
from pathlib import Path
from datetime import datetime, timedelta
import dash
from dash import dcc, html, Input, Output, State, callback_context, no_update
import dash_bootstrap_components as dbc
import plotly.graph_objs as go
import plotly.express as px
import pandas as pd
from backend import (
    multi_server_monitor, fault_analyzer, report_generator,
    get_system_status, get_docker_containers, get_top_processes,
    ALERT_FILE, MONITOR_DATA_FILE, REPORTS_DIR
)

# 初始化Dash应用
app = dash.Dash(
    __name__, 
    external_stylesheets=[dbc.themes.DARKLY, dbc.icons.BOOTSTRAP],
    suppress_callback_exceptions=True,
    title="智能运维监控助手"
)

server = app.server

# 全局配置
REFRESH_INTERVAL = 5 * 1000
MAX_HISTORY_HOURS = 24

# 自定义颜色主题
COLORS = {
    'primary': '#00D4FF',
    'success': '#00FF88',
    'warning': '#FFAA00',
    'danger': '#FF4757',
    'dark': '#1E293B'
}

# ===================== 页面布局 =====================
app.layout = dbc.Container([
    # 顶部导航栏
    dbc.Navbar(
        dbc.Container([
            html.A(
                dbc.Row([
                    dbc.Col(html.I(className="bi bi-server text-primary me-2", style={'fontSize': '1.5rem'})),
                    dbc.Col(dbc.NavbarBrand("智能运维监控助手", className="text-white", style={'fontSize': '1.3rem'})),
                ], align="center"),
                href="#",
                style={"textDecoration": "none"},
            ),
            dbc.Nav([
                dbc.NavItem(dbc.NavLink([html.I(className="bi bi-gauge"), " 监控面板"], href="#monitor", active=True)),
                dbc.NavItem(dbc.NavLink([html.I(className="bi bi-brain"), " AI分析"], href="#ai-analysis")),
                dbc.NavItem(dbc.NavLink([html.I(className="bi bi-exclamation-triangle"), " 告警管理"], href="#alerts")),
                dbc.NavItem(dbc.NavLink([html.I(className="bi bi-server"), " 服务器管理"], href="#servers")),
                dbc.NavItem(dbc.NavLink([html.I(className="bi bi-file-bar-graph"), " 报表中心"], href="#reports")),
            ], className="ms-auto"),
        ]),
        color="dark",
        dark=True,
        className="mb-4 shadow-lg"
    ),

    # 主内容区域
    html.Div([
        # 1. 实时监控面板
        html.Section(id="monitor", className="mb-6"),
        dbc.Row([
            # CPU 使用率
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-cpu text-primary"),
                        html.Span(" CPU 使用率", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dcc.Graph(id="cpu-gauge", config={"displayModeBar": False}),
                        html.Div(id="cpu-value", className="text-center mt-2", style={'fontSize': '1.5rem', 'fontWeight': 'bold'})
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=4),
            
            # 内存使用率
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-memory text-info"),
                        html.Span(" 内存使用率", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dcc.Graph(id="memory-gauge", config={"displayModeBar": False}),
                        html.Div(id="memory-value", className="text-center mt-2", style={'fontSize': '1.5rem', 'fontWeight': 'bold'})
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=4),
            
            # 磁盘使用率
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-hdd-stack text-warning"),
                        html.Span(" 磁盘使用率", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dcc.Graph(id="disk-gauge", config={"displayModeBar": False}),
                        html.Div(id="disk-value", className="text-center mt-2", style={'fontSize': '1.5rem', 'fontWeight': 'bold'})
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=4),
        ], className="mb-6"),

        # 2. 历史趋势图表
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-trending-up text-success"),
                        html.Span(" 资源使用趋势", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dcc.Graph(id="trend-chart", config={"displayModeBar": True})
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=12),
        ], className="mb-6"),

        # 3. AI故障分析面板
        html.Section(id="ai-analysis", className="mb-6"),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-brain text-primary"),
                        html.Span(" AI故障分析", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                dbc.Select(
                                    id="analyze-server-select",
                                    options=[],
                                    value=None,
                                    placeholder="选择服务器进行分析",
                                    className="mb-3"
                                ),
                            ], width=6),
                            dbc.Col([
                                dbc.Button(
                                    [html.I(className="bi bi-search"), " 开始分析"],
                                    id="analyze-btn",
                                    color="primary",
                                    className="w-100",
                                    n_clicks=0
                                ),
                            ], width=6),
                        ]),
                        dcc.Loading(
                            id="analysis-loading",
                            children=[html.Div(id="analysis-result", className="mt-3")],
                            type="circle",
                            color="#00D4FF"
                        ),
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=12),
        ], className="mb-6"),

        # 4. 告警管理
        html.Section(id="alerts", className="mb-6"),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-exclamation-triangle text-danger"),
                        html.Span(" 告警信息", className="ml-2"),
                        dbc.Badge(id="alert-count", color="danger", className="ml-2", pill=True)
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dcc.Loading(
                            children=[html.Div(id="alerts-list", className="overflow-auto", style={"maxHeight": "300px"})],
                            type="circle"
                        ),
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=12),
        ], className="mb-6"),

        # 5. 服务器管理
        html.Section(id="servers", className="mb-6"),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-server text-info"),
                        html.Span(" 服务器管理", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        # 添加服务器表单
                        dbc.Row([
                            dbc.Col([
                                dbc.Input(id="server-name", placeholder="服务器名称", type="text", className="mb-2")
                            ], width=3),
                            dbc.Col([
                                dbc.Input(id="server-host", placeholder="IP地址", type="text", className="mb-2")
                            ], width=3),
                            dbc.Col([
                                dbc.Input(id="server-port", placeholder="SSH端口", type="number", value=22, className="mb-2")
                            ], width=2),
                            dbc.Col([
                                dbc.Input(id="server-user", placeholder="用户名", type="text", value="root", className="mb-2")
                            ], width=2),
                            dbc.Col([
                                dbc.Button([html.I(className="bi bi-plus"), " 添加"], id="add-server-btn", color="success", className="mb-2")
                            ], width=2),
                        ]),
                        # 服务器列表
                        dcc.Loading(
                            children=[html.Div(id="server-list", className="overflow-auto", style={"maxHeight": "250px"})],
                            type="circle"
                        ),
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=12),
        ], className="mb-6"),

        # 6. Top进程
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-sort-down-alt text-warning"),
                        html.Span(" Top 进程", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                html.H6("CPU占用最高", className="text-primary"),
                                html.Div(id="top-cpu", className="overflow-auto", style={"maxHeight": "200px"})
                            ], width=6),
                            dbc.Col([
                                html.H6("内存占用最高", className="text-info"),
                                html.Div(id="top-memory", className="overflow-auto", style={"maxHeight": "200px"})
                            ], width=6),
                        ]),
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=12),
        ], className="mb-6"),

        # 7. 报表中心
        html.Section(id="reports", className="mb-6"),
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader([
                        html.I(className="bi bi-file-bar-graph text-success"),
                        html.Span(" 报表中心", className="ml-2")
                    ], className="bg-dark"),
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                dbc.Button([html.I(className="bi bi-calendar-day"), " 生成日报"], id="daily-report-btn", color="info", className="me-2"),
                                dbc.Button([html.I(className="bi bi-calendar-week"), " 生成周报"], id="weekly-report-btn", color="info"),
                            ], width=6),
                            dbc.Col([
                                html.Div(id="report-status", className="text-center")
                            ], width=6),
                        ]),
                        html.Div(id="report-list", className="mt-3")
                    ])
                ], className="shadow-lg bg-slate-800")
            ], width=12),
        ]),
    ]),

    # 定时刷新
    dcc.Interval(
        id='refresh-interval',
        interval=REFRESH_INTERVAL,
        n_intervals=0
    ),

], fluid=True, className="py-4", style={'backgroundColor': '#0F172A'})

# ===================== 回调函数 =====================

# 1. 更新仪表盘指标
@app.callback(
    [Output('cpu-gauge', 'figure'),
     Output('memory-gauge', 'figure'),
     Output('disk-gauge', 'figure'),
     Output('cpu-value', 'children'),
     Output('memory-value', 'children'),
     Output('disk-value', 'children')],
    [Input('refresh-interval', 'n_intervals')]
)
def update_gauge(n):
    status = get_system_status()
    
    def create_gauge(value, title, color):
        return go.Figure(go.Indicator(
            mode="gauge+number",
            value=value,
            domain={'x': [0, 1], 'y': [0, 1]},
            gauge={
                'axis': {'range': [0, 100], 'tickwidth': 1},
                'bar': {'color': color},
                'steps': [
                    {'range': [0, 60], 'color': '#10B981'},
                    {'range': [60, 80], 'color': '#F59E0B'},
                    {'range': [80, 100], 'color': '#EF4444'}
                ],
                'threshold': {
                    'line': {'color': "#FF0000", 'width': 4},
                    'thickness': 0.75,
                    'value': 90
                }
            },
            title={'text': title}
        ))
    
    return (
        create_gauge(status['cpu_usage'], 'CPU', '#00D4FF'),
        create_gauge(status['mem_usage'], '内存', '#3B82F6'),
        create_gauge(status['disk_usage'], '磁盘', '#F59E0B'),
        f"CPU: {status['cpu_usage']}%",
        f"内存: {status['mem_usage']}%",
        f"磁盘: {status['disk_usage']}%"
    )

# 2. 更新趋势图表
@app.callback(
    Output('trend-chart', 'figure'),
    [Input('refresh-interval', 'n_intervals')]
)
def update_trend_chart(n):
    if not MONITOR_DATA_FILE.exists():
        return go.Figure()
    
    try:
        with open(MONITOR_DATA_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if not data:
            return go.Figure()
        
        df = pd.DataFrame(data)
        df['timestamp'] = pd.to_datetime(df['timestamp'])
        df = df[df['timestamp'] >= datetime.now() - timedelta(hours=MAX_HISTORY_HOURS)]
        
        fig = px.line(df, x='timestamp', y=['cpu_usage', 'mem_usage', 'disk_usage'],
                      labels={'value': '使用率(%)', 'timestamp': '时间'},
                      title='资源使用趋势')
        fig.update_layout(
            template='plotly_dark',
            paper_bgcolor='rgba(0,0,0,0)',
            plot_bgcolor='rgba(0,0,0,0)',
            font={'color': '#fff'}
        )
        return fig
    except:
        return go.Figure()

# 3. 更新告警列表
@app.callback(
    [Output('alerts-list', 'children'),
     Output('alert-count', 'children')],
    [Input('refresh-interval', 'n_intervals')]
)
def update_alerts(n):
    if not ALERT_FILE.exists():
        return html.P("暂无告警记录", className="text-muted"), "0"
    
    try:
        with open(ALERT_FILE, 'r', encoding='utf-8') as f:
            alerts = json.loads(f.read())
        
        alert_items = []
        for alert in alerts[-20:]:  # 只显示最近20条
            alert_type = alert.get('type', 'info')
            color_map = {'内存': 'warning', 'CPU': 'danger', '磁盘': 'primary', 'info': 'info'}
            color = color_map.get(alert_type, 'info')
            
            alert_items.append(
                dbc.Alert([
                    html.Span(f"[{alert.get('time', '')}] ", className="text-muted"),
                    html.Span(alert.get('msg', ''))
                ], color=color, className="mb-1")
            )
        
        return alert_items, str(len(alerts))
    except:
        return html.P("加载告警失败", className="text-danger"), "0"

# 4. 更新服务器列表
@app.callback(
    [Output('server-list', 'children'),
     Output('analyze-server-select', 'options')],
    [Input('refresh-interval', 'n_intervals'),
     Input('add-server-btn', 'n_clicks'),
     Input({'type': 'remove-server', 'index': dash.ALL}, 'n_clicks')],
    [State('server-name', 'value'),
     State('server-host', 'value'),
     State('server-port', 'value'),
     State('server-user', 'value')]
)
def update_server_list(n, add_clicks, remove_clicks, name, host, port, user):
    ctx = callback_context
    trigger_id = ctx.triggered[0]['prop_id'].split('.')[0]
    
    # 处理添加服务器
    if trigger_id == 'add-server-btn' and name and host:
        multi_server_monitor.add_server(name, host, port or 22, user or 'root', '', '', '')
    
    # 处理删除服务器
    if 'remove-server' in trigger_id:
        server_name = eval(trigger_id)['index']
        multi_server_monitor.remove_server(server_name)
    
    servers = multi_server_monitor.list_servers()
    
    if not servers:
        return html.P("暂无服务器，请添加", className="text-muted"), []
    
    items = []
    options = []
    for server in servers:
        options.append({'label': server['name'], 'value': server['name']})
        items.append(
            dbc.ListGroupItem([
                html.Div([
                    html.Strong(server['name']),
                    html.Small(f" {server['host']}:{server['port']}", className="text-muted")
                ], style={'flex': 1}),
                dbc.Button([html.I(className="bi bi-trash")],
                          id={'type': 'remove-server', 'index': server['name']},
                          color="danger", size="sm")
            ], className="d-flex justify-content-between align-items-center mb-1")
        )
    
    return dbc.ListGroup(items, flush=True), options

# 5. AI故障分析
@app.callback(
    Output('analysis-result', 'children'),
    [Input('analyze-btn', 'n_clicks')],
    [State('analyze-server-select', 'value')]
)
def analyze_fault(n_clicks, server_name):
    if not n_clicks or not server_name:
        return html.P("请选择服务器并点击分析按钮", className="text-muted")
    
    try:
        result = fault_analyzer.analyze_fault(
            server_name=server_name,
            monitor_data=multi_server_monitor.collect_all_servers_data().get(server_name, {}),
            alerts=json.loads(ALERT_FILE.read_text(encoding='utf-8')) if ALERT_FILE.exists() else []
        )
        
        return dbc.Card([
            dbc.CardBody([
                html.Pre(result, style={'whiteSpace': 'pre-wrap', 'fontFamily': 'inherit'})
            ])
        ], color="info", inverse=True)
    except Exception as e:
        return html.P(f"分析失败: {str(e)}", className="text-danger")

# 6. 更新Top进程
@app.callback(
    [Output('top-cpu', 'children'),
     Output('top-memory', 'children')],
    [Input('refresh-interval', 'n_intervals')]
)
def update_top_processes(n):
    top_procs = get_top_processes()
    
    cpu_items = []
    for proc in top_procs.get('top_cpu', [])[:5]:
        cpu_items.append(
            html.Div([
                html.Span(f"{proc.get('name', 'Unknown')} ", className="text-primary"),
                html.Span(f"PID:{proc.get('pid', 0)} ", className="text-muted"),
                html.Span(f"{proc.get('cpu_percent', 0)}%", className="text-warning")
            ], className="mb-1")
        )
    
    mem_items = []
    for proc in top_procs.get('top_memory', [])[:5]:
        mem_items.append(
            html.Div([
                html.Span(f"{proc.get('name', 'Unknown')} ", className="text-info"),
                html.Span(f"PID:{proc.get('pid', 0)} ", className="text-muted"),
                html.Span(f"{proc.get('memory_percent', 0)}%", className="text-success")
            ], className="mb-1")
        )
    
    return cpu_items, mem_items

# 7. 生成报表
@app.callback(
    [Output('report-status', 'children'),
     Output('report-list', 'children')],
    [Input('daily-report-btn', 'n_clicks'),
     Input('weekly-report-btn', 'n_clicks')]
)
def generate_report(daily_clicks, weekly_clicks):
    ctx = callback_context
    trigger_id = ctx.triggered[0]['prop_id'].split('.')[0]
    
    status = ""
    if trigger_id == 'daily-report-btn':
        result = report_generator.generate_daily_report()
        status = html.Span(result, className="text-success")
    elif trigger_id == 'weekly-report-btn':
        result = report_generator.generate_weekly_report()
        status = html.Span(result, className="text-success")
    
    # 列出报表文件
    report_files = list(REPORTS_DIR.glob("*.json")) if REPORTS_DIR.exists() else []
    report_links = []
    for rf in sorted(report_files, reverse=True)[:5]:
        report_links.append(
            html.Div([
                html.I(className="bi bi-file-text"),
                html.Span(f" {rf.name}", className="ml-2")
            ], className="mb-1")
        )
    
    return status, report_links

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=8050)