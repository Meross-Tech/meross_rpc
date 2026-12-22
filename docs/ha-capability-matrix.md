# Meross HA 能力矩阵

> 依据当前 `meross_rpc` 代码整理。本文区分“集成代码具备的能力”和“设备固件实际返回/支持的能力”。后者需要使用真实设备和固件版本验证。

## 1. 当前接入范围

| 传输方式 | 当前型号 | HA 接入方式 | 是否依赖 Meross 云 | 当前状态 |
|---|---|---|---|---|
| Wi-Fi RPC | EM01P、EM06P、EM16P | 输入 IP/主机名，可通过 Zeroconf 发现 | 否 | 已实现本地连接 |
| Bluetooth | MS120、MS220、MS420、MS700 | HA Bluetooth adapter 或 ESPHome Bluetooth Proxy | 否 | 已实现本地广播接收；部分控制使用 GATT |
| Meross Hub | 未支持 | 无 | 未知 | 当前项目没有 Hub/子设备模型 |
| MQTT / BThome | 未支持 | 无 | 未知 | 当前项目没有对应协议实现 |

依据：Wi-Fi/Bluetooth 型号和路由见 `custom_components/meross_rpc/const.py`、`config_flow.py`；BLE 型号和协议常量见 `custom_components/meross_rpc/ble/const.py`。

## 2. Wi-Fi RPC 能力矩阵

Wi-Fi 实体根据设备返回的 `status`、`config` 和通道数量动态创建，因此下表描述的是集成代码支持的能力，不等于每个型号都会出现全部实体。

| HA 平台/实体 | 数据来源 | HA 当前能力 | 下行设置 | 出现条件/备注 | 代码依据 |
|---|---|---|---|---|---|
| `switch` | `switch:<id>.output` | 读取开关状态 | 开、关、切换 | 设备存在 `switch:<id>` 通道 | `switch.py` |
| `cover` | `cover:<id>.state/current_pos` | 开、关、停、位置 | 开、关、停、设置位置 | 设备存在 `cover:<id>`；位置设置需要 `cali_state == success` | `cover.py` |
| `sensor` Power | `switch:<id>.apower` | 功率读数 | 否 | 设备返回 `apower` | `sensor.py` |
| `sensor` Voltage | `switch:<id>.voltage` | 电压读数 | 否 | 设备返回 `voltage` | `sensor.py` |
| `sensor` Current | `switch:<id>.current` | 电流读数 | 否 | 设备返回 `current` | `sensor.py` |
| `sensor` Energy | `switch:<id>.month_consumption` | 本月能耗 | 否 | 设备返回对应字段 | `sensor.py` |
| `sensor` EM 电气数据 | `em:<id>` | 功率、电压、电流、日/周/月/累计能耗、回馈能耗、功率因数 | 否 | 依设备返回字段动态出现；`emmerge` 支持合并通道统计 | `sensor.py`、`utils.py` |
| `sensor` 设备温度 | `sys.temperature` | 设备温度 | 否 | 设备返回 `tc` | `sensor.py` |
| `sensor` RSSI | `wifi.rssi` | Wi-Fi 信号强度 | 否 | Wi-Fi station 未被全部关闭 | `sensor.py`、`utils.py` |
| `sensor` Uptime | `sys.uptime` | 运行时间/时间戳 | 否 | 默认禁用显示 | `sensor.py` |
| `binary_sensor` Input | `input:<id>.state` | 输入状态 | 否 | 输入通道不是 button 类型时显示 | `binary_sensor.py` |
| `binary_sensor` Cloud | `cloud.connected` | 云连接状态 | 否 | 诊断实体；不代表 HA 通过云控制 | `binary_sensor.py` |
| `binary_sensor` 故障 | `sys.errors` 或 `switch:<id>.errors` | 过热、过功率、过压、过流、欠压 | 否 | 只有设备返回对应检测字段时显示 | `binary_sensor.py` |
| `binary_sensor` Restart required | 设备配置变化 | 是否需要重载 | 否 | 诊断实体 | `binary_sensor.py` |
| `event` Input | 设备事件 | 按键/输入事件 | 否 | 输入通道是 button 类型时显示 | `event.py` |
| `button` Reboot | RPC | 执行重启 | 重启设备 | Wi-Fi 设备 | `button.py` |
| `button` Check latest firmware | RPC | 检查固件更新 | 触发检查 | Wi-Fi 设备 | `button.py` |
| `update` Firmware | RPC/设备固件信息 | 显示固件更新 | 执行固件更新流程 | 需设备和 RPC 库提供 OTA 能力 | `update.py` |

### Wi-Fi 已确认的下行方法

| HA 操作 | RPC 方法 | 参数 |
|---|---|---|
| 开关打开 | `Switch.Action.Set` | `{id, action: "on"}` |
| 开关关闭 | `Switch.Action.Set` | `{id, action: "off"}` |
| 开关切换 | `Switch.Action.Set` | `{id, action: "toggle"}` |
| 窗帘打开/关闭/停止 | `Cover.Action.Set` | `{id, action: "open/close/stop"}` |
| 窗帘设置位置 | `Cover.Pos.Set` | `{id, pos}` |
| 设备重启 | 由 `aiorefoss` 封装 | 无 |
| 固件检查/更新 | 由 `aiorefoss` 封装 | 无 |

当前代码没有把一般的 `config` 字段做成 HA 可编辑的 Number、Select、Switch 或服务。因此“协议里有配置字段”不等于“HA 已经支持下行设置”。

## 3. BLE 能力矩阵

| 型号 | 状态/传感器 | 事件 | 当前下行能力 | 连接要求 |
|---|---|---|---|---|
| MS120 | 电池、温度、湿度、露点、绝对湿度、VPD | 无 | Identify、心跳、读取温湿度历史 | 主要依靠广播；历史读取使用 GATT |
| MS220 | 电池、门状态、可选长时间开门/关门/振动告警、连接状态 | 单击、双击、门铃 | Identify、心跳 | GATT 可连接；状态主要来自广播 |
| MS420 | 电池、水浸、下雨、冻害、连接状态 | 无 | Identify、心跳 | GATT 可连接；状态主要来自广播 |
| MS700 | 电池、温度、湿度、露点、绝对湿度、VPD、连接状态 | 最多 9 个按键事件，按屏幕启用状态动态创建 | Identify、心跳 | GATT 可连接；状态主要来自广播 |

BLE 当前没有通用的 HA 配置下行实体，例如告警阈值、广播周期、设备名称、告警开关等。MS220 的告警实体是根据设备广告中的 `alarm_enable_map` 判断是否显示，不是由 HA 修改该配置。

## 4. “传感器和 HA 下行设置”结论

### 已经可以直接对外承诺的能力

- Wi-Fi 开关：状态读取、开、关、切换。
- Wi-Fi 窗帘：状态读取、开、关、停；校准成功后支持位置设置。
- Wi-Fi 电气设备：功率、电压、电流、能耗等只读数据，具体字段依固件返回值而定。
- Wi-Fi 设备：重启、固件检查/更新入口。
- BLE 设备：广播状态和传感器读取；部分型号支持 Identify、心跳和历史数据读取。
- BLE 按键、门铃、水浸等：以 HA event/binary_sensor 形式上报。

### 不能直接宣称已支持的能力

- 所有设备的所有配置项都可以在 HA 设置。
- 所有 Wi-Fi 产品都能通过本集成接入。
- Meross Hub 可以作为 HA 的 BLE Hub。
- Hub 下挂子设备可以被 HA 发现和控制。
- BThome 已兼容。
- 云端日志保存周期由当前集成控制。

## 5. 建议产品、固件、云端共同补充的字段

对每个产品型号至少补充以下信息：

| 字段 | 需要确认的问题 |
|---|---|
| 型号/固件版本 | 哪些固件版本实际支持该能力？ |
| 状态字段 | HA 是否已经读取？上报还是轮询？ |
| 下行字段 | 是否支持设置？RPC 方法、参数和返回码是什么？ |
| 实时性 | 状态变化多久能到 HA？断线重连后是否补报？ |
| 本地能力 | 不登录 Meross 云，是否仍可读取、控制和配置？ |
| 并发冲突 | HA、Meross App、云端同时操作时谁是最终状态？ |
| 安全风险 | 是否涉及密码、配网、固件升级、恢复出厂等高风险操作？ |
| 兼容性 | 旧固件不支持时，HA 应隐藏、报错还是降级？ |

## 6. 建议当前迭代顺序

1. 用真实设备和固件版本填完本矩阵中的“出现条件”和“固件版本”。
2. 对 Wi-Fi RPC 中已有但未暴露的只读状态，先补充传感器实体。
3. 对确实需要 HA 设置的配置项，逐项确认 RPC 下行方法、权限和失败回滚，再设计 HA Number/Select/Switch 或服务。
4. 优先补充测试，覆盖状态上报、下行成功、下行失败、设备离线、重连和旧固件兼容。
5. BThome、Hub、MQTT 和云端日志单独立项，不要混入当前本地 RPC/BLE 能力的验收范围。

