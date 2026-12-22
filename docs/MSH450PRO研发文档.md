


版本号	修改时间	编辑人	备注
1.00.00	2026-08-10	张勇(AI)	文档发布地址：https://jira.meross.cn/doc/pages/viewpage.action?pageId=111462089
1.00.01	2026-08-10	张勇(AI)	新增 0x80 灯开关及亮度控制协议
MSH450PRO 研发文档
1.子设备通信架构设计

说明：

由于产品需求子设备设备支持数量较多（32个），平台不支持同时与32个蓝牙外围设备同时建立连接，故子设备与网关之间采用广播方式上报同步数据，必要情况下网关会主动连接子设备传输数据，下文会进行详细说明
此处对协议框架及指令进行描述定义，后续也在此处更新，与产品强相关的功能在其研发文档中进行说明
1.1.通信协议框架

数据传输分可靠与不可靠两种，不可靠传输是无连接广播，可靠传输则需要建立连接，带确认机制。

1.1.1.属性交互格式

网关与子设备之间的单个属性数据采用TLV格式，多个属性数据采用拼接方式进行组合，如下图所示：

T（1byte）：属性标志位，不同属性的值不同，0xF0~0xFF保留，其余根据需求在此文档更新，Tag功能见附表

L（广播1byte，连接中2byte）：属性数据的占用长度

V（L定义的长度）：属性数据

字段数据统一采用大端序

附通用Tag表：

分类	T值	功能说明	方向	L属性长度	取值
指令	0x01	特殊指令	up/down	0x01	0x03：解绑
0x04：请求时间
0x05：Identify
0x06：Heartbeat
0x07：OTA 开始
0x08：OTA 结束
0x09：CLTK 密钥更新
0x0A：请求主机连接
0x0B：开启 Matter 广播
0x0C：通知进入 OTA 模式
0x0D：蓝牙产测通过
指令	0x02	查询指令	down	0x01	需要查询的Tag，触发设备上报对应Tag；如取值 0x15 则设备会上报软件版本
指令	0x03	ACK响应值	up	0x02	设备错误码
指令	0x04	CLTK密钥分发	down	非定长	具体详见对应子设备文档
指令	0x05	CLTK确认	up	非定长	具体详见对应子设备文档
指令	0x06	设备TAG支持列表(ability)	up	非定长	1字节代表1个支持的TAG，仅支持主机查询
指令	0x07	删除历史记录	up/down	0x01	1字节要删除历史记录的TAG
指令	0x10	OTA Ready	up	0x05	具体定义详见OTA部分
指令	0x11	OTA Meta	down	0x17	
指令	0x12	OTA Meta Ack	up	0x02	
指令	0x13	OTA Data	down	非定长	
指令	0x14	OTA Data Ack	up	0x03	
信息	0x15	软件版本	up	非定长(4字节倍数)	每组的byte 0：mcu id(0为设备本身mcu)；byte 1~3：0x000000~0xFFFFFF，对应0.0.0~255.255.255
信息	0x16	硬件版本	up	非定长(4字节倍数)	每组的byte 0：mcu id(0为设备本身mcu)；byte 1~3：0x000000~0xFFFFFF，对应0.0.0~255.255.255
信息	0x17	电池电量	up	0x01	0~100
信息	0x18	HUB配对状态	up/down	0x01	0：未配对 1：已配对
信息	0x19	本机设备地址	up	0x0a	10字节sid
信息	0x1a	用户userid	up/down	0x04	有效值0x00000000~0xFFFFFFFE，0xFFFFFFFF保留(未绑定手机状态)
信息	0x1b	matter qrcode	up	非定长	matter配网二维码数据，字符串形式
信息	0x1c	matter manualcode	up	非定长	matter手动配对码，字符串形式
信息	0x1d	matter fabric信息	up	非定长	见 ms605子设备和网关通信文档
信息	0x1e	设备状态信息	up	非定长	见 ms605子设备和网关通信文档
信息	0x1f	子设备索引	down	0x01	给子设备分配的索引号
信息	0x4a	message id	up/down	0x02	byte0：设备index；byte1：消息id
信息	0x4b	ack message id	up	0x01	设备端所回应HUB端指令的message id号
信息	0x50	serial number	up	非定长	字符串，用于matter
信息	0x51	coap_userid	up/down	0x04	有效值0x00000000~0xFFFFFFFE，0xFFFFFFFF保留(未绑定coap状态)
信息	0x53	dev_info	up	非定长	获取设备基本信息
功能	0x20	DND模式	up/down	0x01	0：关闭 1：开启
功能	0x21	同步时间	down	0x04	时间戳
功能	0x22	温度	up	0x02	0x0000~0xFFFF
功能	0x23	湿度	up	0x02	0x0000~0xFFFF
功能	0x24	光照	up	0x02	0x0000~0xFFFF
功能	0x25	开关	up/down	0x01	0：关闭 1：开启
功能	0x26	当前时间	up/down	0x4	时间戳
功能	0x27	报警设置	up/down	非定长	单个报警设置以1字节id1字节功能形式设置（详见对应设备文档）；如设置id1功能设置报警声音2(假设功能0x02)则为0x0102，n个功能则2n字节；0x80之后是通用的，所有设备相同；见BLE通用协议
功能	0x28	报警状态	up	非定长	1byte报警状态，4byte报警时间戳，每多1个报警状态则多5byte相同数据，状态定义详见设备文档
功能	0x29	设置sensor使能	up/down	0x01	按位设置，0x05表示0101则：sensor3失能，sensor2使能，sensor1失能，sensor0使能
功能	0x2a	设置时区	down	9*N（N的范围1~20）	时间偏移量，int类型，组成：4byte 下一次夏令时冬令时切换时间点（0时区时间）+4byte 切换时的时间偏移+1byte是否是夏令时（0=冬令时，1=夏令时）
功能	0x2b	童锁	up/down	0x01	0：关闭 1：开启
功能	0x30	设置sensor的seg	up/down	非定长	见ms605子设备和网关通信文档
功能	0x31	设置sensor存在/无人时间	up/down	非定长	见ms605子设备和网关通信文档
功能	0x32	设施seg使能失能	up/down	0x01	按位设置，0x05表示0000 0101则：只有seg0和seg2使能
功能	0x33	设置seg每段触发和阈值	up/down	非定长	见ms605子设备和网关通信文档
功能	0x34	设置雷达工作模式	up/down	0x01	1：雷达模式，2：雷达加热释电辅助，3：热释电加雷达辅助，4：空间学习
功能	0x35	雷达seg距离	up	非定长	见ms605子设备和网关通信文档
功能	0x36	设置雷达输出模式	up/down	0x01	0：只有有人无人切换的时候，雷达上报数据，1：雷达立刻上报数据
功能	0x37	雷达输出模式1	up	非定长	见ms605子设备和网关通信文档
功能	0x38	热释电数据	up	非定长	见ms605子设备和网关通信文档
功能	0x39	存在历史记录总个数	up	0x02	见ms605子设备和网关通信文档
功能	0x3a	存在历史记录	up/down	非定长	见ms605子设备和网关通信文档
功能	0x3b	光照历史记录总个数	up	0x02	见ms605子设备和网关通信文档
功能	0x3c	光照历史记录	up/down	非定长	见ms605子设备和网关通信文档
功能	0x3d	灵敏度设置	up/down	0x01	灵敏度
功能	0x3e	空间学习结果	up	0x01	0：失败，1：成功
功能	0x3f	设置串口日志	up/down	0x01	0：关闭，1：开启
功能	0x40	sensor状态	up	非定长	见ms605子设备和网关通信文档
功能	0x41	按键功能设置	up/down	非定长	单个按键以1字节id1字节功能形式设置（详见对应设备文档）；如按键1功能开启LED(假设功能0x02)则为0x0102，n个按键则2n字节
功能	0x42	按键触发状态	up	0x01	详见设备文档，按位判定状态
功能	0x43	浸水状态	up	0x01	bit0：是否滴水 bit1：是否积水 bit2：是否结冰
功能	0x44	浸水历史记录个数	up	0x02	0~65535
功能	0x45	浸水历史记录	up/down	非定长	down：2byte开始索引，2byte结束索引，如0x00010004为查1~4索引记录；up：2byte索引，4byte时间戳，3byte浸水或报警状态；见ms420ble协议
功能	0x46	温度历史记录个数	up	0x02	0~65535
功能	0x47	温度历史记录	up/down	非定长	down：2byte开始索引，2byte结束索引，如0x00010004为查1~4索引记录；up：2byte索引，4byte时间戳，2byte温度
功能	0x48	湿度历史记录个数	up	0x02	0~65535
功能	0x49	湿度历史记录	up/down	非定长	down：2byte开始索引，2byte结束索引，如0x00010004为查1~4索引记录；up：2byte索引，4byte时间戳，2byte湿度
功能	0x4a-0x4b	前面已占用		；	
功能	0x4c	温湿度报警记录个数	up	0x02	0~65535
功能	0x4d	温湿度报警记录	up/down	非定长	up：BLE通用协议
功能	0x4e	门磁历史记录个数	up	0x02	0~65535
功能	0x4f	门磁历史记录	up/down	非定长	up：BLE通用协议
功能	0X52	设备供电模式	up	0x01	见MTS220b协议
功能	0x54	coap header	up/down	非定长	coap通信hear内容 见coap协议
功能	0x55	coap 密钥交互	up/down	非定长	coap 密钥交互流程使用 见coap协议
功能	0x56	coap bind	up/down	非定长	coap绑定信息 见coap协议
功能	0x57	时区名称	up/down	非定长	
功能	0x50-0x5f	前面已占用		；	
功能	0x60	温度单位	up/down	0x01	0: 摄氏度，1:华氏度
功能	0x61	蜂鸣器设置	up/down	0x01	bit0-bit5：表示哪种报警声音，范围0-63， ms420用到0-6；bit6：如果为1，表示需要立即响一下，用于测试声音；bit7：蜂鸣器报警使能
功能	0x62	设置传感器采样时间		；	见ms605子设备和网关通信文档
功能	0x63	文件下载	up/down		见：BLE通用协议
功能	0x64	SummerMode	up/down	0x01	1- 常规mode 2- Summer Mode 见MTS220b协议
功能	0x65	亮度设置	up/down	不定长	见MTS220b协议
功能	0x71	模式温度	up/down	不定长	见MTS155协议文档
功能	0x72	工作模式	up/down	0x04	加热状态：0：闲置 1：加热；工作模式：0：manual 1：heat 2：cool 3：auto 4：economy；见MTS155协议文档
功能	0x73	开窗检测	up/down	0x04	0：关闭；1：打开；开窗状态：1表示开窗，0表示没有开窗。；SET操作中置为0表示从开窗检测状态恢复到正常状态；见MTS155协议文档
功能	0x74	schedule	up/down	不定长	见MTS155协议文档
功能	0x75	电机校准	up/down	不定长	enable：0=关闭该校准计划，1=按计划执行校准 1字节；days：1-60 1字节；minutes：0-1439 2字节；1：立即执行电机校准 见MTS155协议文档
功能	0x76	holdAction	up/down	不定长	见MTS155协议文档
功能	0x77	防冻保护	up/down	不定长	见MTS155协议文档
功能	0x78	控温灵敏度设置	up/down	0x04	见MTS155协议文档
功能	0x79	天历史记录个数	up	0x02	见MTS155协议文档
功能	0x7a	天历史记录	up/down	非定长	见MTS155协议文档
功能	0x7b	设置光照判断存在状态模式	up/down	0x01	见ms605子设备和网关通信文档
功能	0x7c	设置光照判断存在状态阈值	up/down	0x02	见ms605子设备和网关通信文档
功能	0x7d	按键历史记录个数	up		见ms700协议
功能	0x7e	按键历史记录	up/down		见ms700协议
功能	0x7f	调试信息	up	不定长	主要是重启原因，次数，rx 的rssi等等
功能	0x80	灯开关及亮度控制	up/down	2 × N	每组为 1 字节灯 ID + 1 字节亮度，可一次控制或上报多个灯；详见下文
功能	0x81	烟感状态	up/down	查询 0 B；上报 2～4 B	key(1 B)+value(1 B) 组：key 0x00 为 main_status、key 0x01 为 installation；查询 Value 为空，上报按当前可读 key 组。不含电池 mV、快照有效性或静音剩余时间；见 MA35X 协议文档
功能	0x82	烟感历史记录个数	up/down	查询 0 B；回复 2 B	his_num(u16)，当前可查询记录数；索引为 0 基逻辑偏移 0～his_num-1；见 MA35X 协议文档
功能	0x83	烟感历史记录	up/down	查询 4 B；上报非定长	down：start_idx(u16)+end_idx(u16)，0 基逻辑偏移、含两端；up：每条固定 9 B＝index2＋UTC4＋data_type1＋event_value1＋location_id1，可拼接多条，连接通道单次最多 20 条；见 MA35X 协议文档
功能	0x84	自动自检配置	up/down	0x04	enable(1 B，1 开/2 关)+day(1 B，1..30)+timeOffset(u16 大端，当地 00:00 起分钟数 0..1439)；MA251 无线保存并月调度，见 MA35X 协议文档
功能	0x85	烟感控制	up/down	非定长	多组 key(1 B)+value，不带 len；各 key 的 value 长度按协议表定义，不设固定组数/总长上限；key 0x00 弱提醒使能、0x01 手动测试、0x02 静音（value 0x00/0x14/0x15/0x16/0x1A/0x1B/0x1D）、0x03 联动声光 enable/disable；见 MA35X 协议文档
特殊功能	0xF0-0xF6	设备私有协议	up/down	非定长	详见对应设备研发文档
特殊功能	0xF7	设备通用子协议	up/down	非定长	tlv，格式为：2byte tag + 2byte len + data(长度为len)，可多个tlv组合 见通用子协议(subtag)
灯开关及亮度控制（Tag 0x80）

用于控制或上报一个或多个灯的开关及亮度。Value 由一组或多组 [light_id][brightness] 连续组成：

[light_id_0: 1 B][brightness_0: 1 B]
[light_id_1: 1 B][brightness_1: 1 B]
...




字段	长度	取值	定义
light_id	1 B	0～255	灯 ID，同一设备内唯一
brightness	1 B	0～100	亮度百分比；0 表示完全关闭，100 表示完全开启，1～99 表示对应亮度

协议规则：

Tag：0x80。
方向：up/down，下行用于控制，上行用于状态上报。
Length 必须是 2 的整数倍，计算方式为 2 × 灯数量。
每组数据独立控制一个灯，同一条 TLV 可以携带多个灯。
brightness 的 101～255 为非法值，接收方应拒绝该命令。
同一报文中不应重复出现相同的 light_id。

示例：将灯 0 关闭、灯 1 设置为 50% 亮度、灯 2 完全开启：

80 00 06 00 00 01 32 02 64

其中 00 06 表示 Value 长度为 6 字节，后续三组数据分别为 00 00、01 32、02 64。

1.1.2.广播报文载荷数据格式

此处例举两个属性数据（温度假定T为0x10、湿度假定T为0x11）的情况，实际根据需求报文内容会动态变化，这里为明文形式，如有加密详见具体子设备文档。

设备地址为蓝牙报文头部封装的广播地址（6字节）。

如要添加message id的tlv，则必须放置在第一个

注：广播为非定向广播。

CRC8使用CRC-8-ATM（多项式0x07，初始值：0x00）

地址偏移(byte)	0~3	4	6	7	8~9	10	11	12~13	14
字段名称	manufacturer data	subdev type	T1	L1	V1	T2	L2	V2	crc8
字段说明	厂商自定义数据标志（蓝牙标准广播数据类型）	设备类型	属性标签，这里是温度	长度	数值	属性标签，这里是湿度	长度	数值	循环冗余校验(仅校验tlv)
取值	长度 + 0xFF + 2字节厂商ID	0x90(ms100f)	0x10	0x02	-	0x11	0x02	-	-

特殊广播：使用子设备按键等方式触发的高频广播，会携带设备地址及配对情况来帮助手机APP完成设备连接

注：和HUB配对完成后userid不变（如原为0xFFFFFFFF则保持0xFFFFFFFF），HUB配对状态置1；和手机配对完成后HUB配对状态不变，用户userid变为手机下发的userid

地址偏移(byte)	0~3	4	6	7	8~15	16	17	18	19	20	21~24	25
字段名称	manufacturer data	subdev type	T1	L1	V1	T2	L2	V2	T3	L3	V3	crc8
字段说明	厂商自定义数据标志（蓝牙标准广播数据类型）	设备类型	子设备sid	长度	sid	HUB配对状态	长度	配对状态	用户userid	长度	userid	循环冗余校验(仅校验tlv)
取值	长度 + 0xFF + 2字节厂商ID	0x90(ms100f)	0x19	0x08	-	0x18	0x01	-	0x1a	0x04	-	-
1.1.3.连接报文说明

网关与子设备需要建立连接以交互数据的情况，不区分具体实现的功能，统一采用同一UUID传输，主机使用write给从机发数据，从机使用notify给主机发数据，数据遵循上述TLV格式。

连接过程中，主机需要定期发送心跳保活，否则设备会主动断联（30s超时）。

message id参数在一发一收的报文中需要一致，连续的不同报文message id参数需要自增。

CRC16使用CRC16-CCITT (多项式：0x1021，初始值：0xFFFF)

正式参数：

gatt主服务uuid：99e7be30-0001-4c6b-98a2-70fcb3471a72

发数据特征uuid：99e7be30-0002-4c6b-98a2-70fcb3471a72

收数据特征uuid：99e7be30-0003-4c6b-98a2-70fcb3471a72

调试用参数：

设备类型：0xc0(ms605)

gatt服务uuid：0xFFF0

收发数据特征uuid：0783b03e-8535-b5a0-7140-a304d2495cba

地址偏移(byte)	0~1	2	3~4	5	6	7	8-9	10~11	12	13-14	15~16	17~18	19~20
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	V1	T2	L2	V2	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	属性标签，这里表示温度	数据长度	属性数值	属性标签，这里表示湿度	数据长度	属性数值	crc校验(len后~crc16前)	帧尾
取值	0x55AA	0x90(ms100f)	0x000C	见下方 Trigger Source 表	0x00~0xFF；固件主动上报固定为0x00；APP可用范围：0x01~0xFF	0x10	0x0002	-	0x11	0x0002	-	-	0xAA55

Trigger Source：

值	定义	值	定义
0x00	MRS_TRIGGER_SRC_Unknown	0x0A	MRS_TRIGGER_SRC_iOS
0x01	MRS_TRIGGER_SRC_DevBoot	0x0B	MRS_TRIGGER_SRC_iOSLocal
0x02	MRS_TRIGGER_SRC_DevBind	0x0C	MRS_TRIGGER_SRC_Android
0x03	MRS_TRIGGER_SRC_DevBtn	0x0D	MRS_TRIGGER_SRC_AndroidLocal
0x04	MRS_TRIGGER_SRC_DevPhysical	0x0E	MRS_TRIGGER_SRC_TestQa
0x05	MRS_TRIGGER_SRC_DevAtf	0x0F	MRS_TRIGGER_SRC_OverHeat
0x06	MRS_TRIGGER_SRC_DevTmr	0x10	MRS_TRIGGER_SRC_IOS_BLE
0x07	MRS_TRIGGER_SRC_DevCli	0x11	MRS_TRIGGER_SRC_Android_BLE
0x08	MRS_TRIGGER_SRC_HomeApp	0x12	MRS_TRIGGER_SRC_HUB_BLE
0x09	MRS_TRIGGER_SRC_MatterApp	0x13	MRS_TRIGGER_SRC_HA_BLE

注：因coap沿用蓝牙协议，trigger source字段映射需与云端保持同步，云端文档链接：设备的triggerSrc定义

1.1.4.协议时序图

配对时序图（进入配对逻辑根据产品需求定义）

注释：

①：网关和子设备都在配对模式时，子设备发送携带配对请求的广播报文，网关收到后连接子设备开始配对

②：使用固定密钥加密传输网关生成CLTK的（Custom LTK，非蓝牙标准LTK，为Meross自定义密钥，各产品可不同，如XOR/AES）

③：配对完成，数据通信使用CLTK加密

上报时序图

注释：

①：普通不需要回复确认的数据上报（如温湿度的更新），只需子设备单方面广播

②：需要回复确认的数据上报（如温控阀开关状态改变），网关连接子设备发送Data Reply进行确认

③：如子设备支持离线模式，则网关定期进行心跳连接刷新子设备在线状态

下发时序图

注释：

①：网关如果有指令需要下发给子设备，则网关在子设备广播数据时连接，然后完成数据交互再断开连接

②：无指令下发则只有子设备广播上报，不建立连接

OTA时序图

注释：

①：在子设备广播数据时连接，下发OTA Cmd及Meta数据，如果子设备接受OTA则开始OTA流程，Cmd和Meta内容见OTA部分说明

②：数据包交互，采用Request+Resp模式一收一发

③：子设备升级完成后采用广播方式向网关发送升级结果（需要网关回复）

2.蓝牙OTA协议说明
2.1.状态转移图

协议状态转换图（HUB端/APP端）

协议状态转换图（子设备端）

2.2.发送窗口说明

下文所述窗口及掩码的概念：

设定单次连续传输数据包的数量为window size窗口大小（HUB→子设备），window offset窗口偏移为单次连续传输数据包中包的序号（从0开始）。

ACK回传的掩码每一bit对应一帧数据包，bit为1所对应的数据包代表超时需要重发（子设备->HUB）。

说明框图如下：

因此image_size镜像总大小、frame_size单帧镜像包长、window_size窗口大小、max_window_index最大数据包索引有以下计算关系

max_window_index = (image_size / frame_size) / window_size - 1;

if((image_size / frame_size) % window_size) != 0) {

max_window_index++;

}

2.3.协议字段说明

OTA协议仍采用TLV格式进行交互，其中V中的协议字段说明如下。

Ready帧

地址偏移(byte)	0	1	2	3-4
字段名称	accepted	code	check_type	frame_size
字段说明	是否接受更新	拒绝更新原因	数据完整性校验类型	单帧镜像包长
取值说明	0：拒绝；1：接受	0：接受更新；1：低电量；2：子设备没有或使用了错误的bootloader；3：子设备目前的状态不适合升级（比如正处于故障状态）	1：MD5校验；2：CRC校验；3：HASH256校验	范围1~65535

Meta帧

地址偏移(byte)	0	1~4	5	6	长度不定
字段名称	mcu_index	image_size	window_size	check_type	check
字段说明	升级的MCU索引	镜像总大小	单次传输帧个数	数据完整性校验类型	镜像数据校验参考结果
取值说明	多MCU的设备指定要升级的MCU用，单MCU设备填0	4字节	1~8	1：MD5校验；2：CRC校验；3：HASH256校验	根据check_type改变

Meta Ack帧

地址偏移(byte)	0	1
字段名称	accepted	code
字段说明	是否接受更新	拒绝更新原因
取值说明	0：拒绝；1：接受	0：接受更新；1：低电量；2：镜像大小超过上限

Data帧：

地址偏移(byte)	0-1	2	3~65536非定长
字段名称	window_index	window_offset	image
字段说明	镜像数据包索引	帧数据在窗口内偏移	镜像数据
取值说明	0~65535（按包顺序）	-	-

Data Ack帧

地址偏移(byte)	0-1	2
字段名称	window_index	window_bitmap
字段说明	镜像数据包索引	数据包接收掩码
取值说明	0~65535（按包顺序）	第1bit为第一个数据包的接收结果，；第2bit为第二个数据包的接收结果，；以此类推；；bit为0：接收成功；bit为1：接收失败
3.WIFI模块及蓝牙模块通信设计
3.1.协议框架
地址偏移(byte)	0~2	3	4-5	6 ~ n - 1	n
字段名称	fix header	dp id	len	data	crc8
字段说明	固定报头	指令	数据长度	数据	循环冗余校验
取值	send：0x55aa01；ack：0x55aa02；send(subdev connect):0x55aa03；detect：0x55aa04	0x00：ble子设备连接数据；0x01：ble子设备广播数据；0x02：433子设备数据；...	-	根据指令内容长度会发生变化，详见指令说明	-
3.2.音频/OTA传输协议（payload部分）

header

地址偏移(byte)	0
字段名称	type
字段说明	包类型
取值	start: 0x01；start ack: 0x02；data: 0x03；data ack: 0x04

start(包含header)

地址偏移(byte)	0	1~4	5~6	非定长（最大16byte，仅音频用）
字段名称	type	total size	index(audio)/packet size(ota)	id
字段说明	包类型	总大小	更新语音的索引/包长	音频文件名
取值	0x01	-	0~15/1~65535	-

start ack(包含header)

地址偏移(byte)	0	1~4	5~6	7
字段名称	type	total size	index(audio)/packet size(ota)	code
字段说明	包类型	总大小	更新语音的索引/包长	状态码
取值	0x02	-	0~15/1~65535	0:：成功，1：失败

data(包含header)

地址偏移(byte)	0	1~2	3~4	5~5+n-1
字段名称	type	index	len	data
字段说明	包类型	当前索引（总/单包）	数据长度	数据
取值	0x03	-	1~65535	-

data ack(包含header)

地址偏移(byte)	0	1~2	3
字段名称	type	index	code
字段说明	包类型	窗口（总/单包）	状态码
取值	0x04	-	0:：成功，1：失败
3.3.指令说明
cmd	功能说明	长度	取值
0x00	转发子设备广播数据	-	头部固定为subdev type(1 byte) + addr(6 byte)
0x01	子设备数据传输（连接态）	-	头部固定为0x55AA + subdev type(1 byte) + addr(6 byte) + len(2 byte) + trigger source(1 byte) + message id(1 byte)
0x02	转发子设备433数据	-	原样转发
0x03	播放音频	0x01	需要播放的音频index
0x20	重启蓝牙模块	0x00	-
0x21	设置蓝牙MAC	0x06	6字节mac
0x22	设置发射功率	0x01	0~10（dbm）
0x40	重新初始化433模块	0x00	-
0x41	设置433工作信道	0x01	对应工作信道(0~3)
0x50	版本号	0x00	-
0x60	ota	非定长	详见上述协议
0x61	音频数据更新	非定长	详见上述协议
0x62	FAC产测	非定长	下行不携带数据，上行携带1 byte数据：1：成功，2：失败
4.蓝牙模块架构（FR3036）