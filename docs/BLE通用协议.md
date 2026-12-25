


版本号	修改时间	编辑人	备注
1.00.00	2026-01-28	张勇(AI)	初版；文档发布地址：https://jira.meross.cn/doc/pages/viewpage.action?pageId=140220496
1.00.01	2026-03-30	张勇(AI)	修改按键设置 0表示永久静音
1.00.03	2026-05-28	张勇(AI)	增加按键历史记录
BLE通用协议

协议使用说明（已确认）

手机和网关共用这套协议，但长度字段 L 的字节数需要按对应传输格式区分。手机直连 BLE 的 L 字段均占 2 字节；本文手机 BLE 帧中的 L1 位于偏移 8～9。网关侧的 L 字段长度需按网关协议确认。

L1 的数值表示后续 Value 的字节数，不表示 L1 自身的字节数。例如 L1 = 1 时，L1 仍占偏移 8～9，1 字节的 Value 从偏移 10 开始。

Confluence 页面版本：55，更新时间：2026-06-02 17:47:57（UTC+8）。

温度

0x22

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	temperature	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	温度查询	长度	int16
保留2位小数，值*100	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x22	2	
	-	0xAA55

单位摄氏度， 10.5度的话，就是1050， 对应就是0x04 0x1a

湿度

0x23

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	humidity	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	湿度查询	长度	int16
保留1位小数，值*10	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x23	2	
	-	0xAA55

20.8%， 就是208，对应就是0x00 0xd0

报警设置

0x27

通用部分见ms450pro 研发文档

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	11	12	13	...	...	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	func1	func1_v	func2	func2_v	funcx	funcx_v	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	报警设置	长度	功能1	功能1对应的值	功能2	功能2对应的值	功能x	功能x对应的值	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x27	2n(1个功能两个字节)	见下表	见下表	见下表	见下表	见下表	见下表	-	0xAA55




功能	value
128： trigger_source	ms450pro 研发文档 trigger source
129：解除报警	0
130：声音控制	1、发出声音 2、停止声音
131：声音控制时长高字节	

132：声音控制时长低字节	和131组成时间，单位秒
按键设置

MS120 使用 0x41 功能 0 配置 App、物理按键和 HA 共用的静音时长。静音动作只发送 0x27 功能 130、值 2，不使用功能 131、132。

0x41

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	11	12-13	14-15
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	func1	func1_v	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	报警状态	长度	功能1	功能1对应的值	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x41	0x02	见下表	见下表	-	0xAA55




0： 告警时单击按键	静音时长
0-255，单位分钟
0 表示永久静音（MS120 特指仅本次报警静音，报警解除后下次重新触发可响铃）
1：按键使能	0-不使能
1-使能
没有此字段的设备都是使能

这里的按键使能主要用于门磁，不使能，就无法通过按键静音和恢复出厂， 门铃模式时设备会放到门外

单位设置

0x60

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	unit	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	温度单位	长度	温度单位	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x60	1	0:摄氏度
1:华氏度	-	0xAA55
蜂鸣器设置

0x61

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	beep	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	湿度查询	长度	蜂鸣器设置	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x61	1	bit0-bit5：表示哪种报警声音，范围1-63
bit6：如果为1，表示需要立即响一下，用于测试声音
bit7：蜂鸣器报警使能	-	0xAA55
温度历史记录
删除

0x07

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	11-12	13-14
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_tag	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	删除	长度	历史记录对应tag	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x07	0x01	0x47	-	0xAA55
查询个数

0x46

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x46	0x00	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_num	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录数量	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x46	0x02	0-65535	-	0xAA55
查询数据

0x47

send

每次最多查询50条

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15	16-17
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_start_idx	his_end_idx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录开始索引	历史记录结束索引	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x47	0x04	0-65535	0-65535	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-15	16-17	...	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his1_idx	his1_timestamp	tempture	hisx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	报警状态	长度	历史记录1的索引	历史记录1的时间戳	int16
保留2位小数，值*100	其他历史记录，结构和历史记录1相同	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x47	8n（1条记录8个字节）	0-65535	-	
	
	-	0xAA55

温度单位是摄氏度

湿度历史记录
删除

0x07

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	11-12	13-14
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_tag	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	删除	长度	历史记录对应tag	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x07	0x01	0x49	-	0xAA55
查询个数

0x48

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x48	0x00	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_num	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录数量	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x48	0x02	0-65535	-	0xAA55
查询数据

0x49

send

每次最多查询50条

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15	16-17
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_start_idx	his_end_idx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录开始索引	历史记录结束索引	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x49	0x04	0-65535	0-65535	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-15	16-17	...	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his1_idx	his1_timestamp	humidity	hisx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	报警状态	长度	历史记录1的索引	历史记录1的时间戳	int16
保留1位小数，值*10	其他历史记录，结构和历史记录1相同	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x49	8n（1条记录8个字节）	0-65535	-	
	
	-	0xAA55
温湿度报警记录
删除

0x07

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	11-12	13-14
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_tag	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	删除	长度	历史记录对应tag	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x07	0x01	0x4d	-	0xAA55
查询个数

0x4c

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4c	0x00	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_num	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录数量	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4c	0x02	0-65535	-	0xAA55
查询数据

0x4d

send

每次最多查询50条

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15	16-17
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_start_idx	his_end_idx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录开始索引	历史记录结束索引	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4d	0x04	0-65535	0-65535	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-15	16	17	18	19	...	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his1_idx	his1_timestamp	his_byte0	his_byte1	his_byte2	his_byte3	hisx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	报警状态	长度	历史记录1的索引	历史记录1的时间戳	bit0-bit3:温度报警
0：无效
1：触发
2：解除
bit4-bit7:相对湿度报警
0：无效
1：触发
2：解除	bit0-bit3：绝对湿度报警
0：无效
1：触发
2：解除
bit4-bit7：露点温度报警
0：无效
1：触发
2：解除	bit0-bit3:VPD报警
0：无效
1：触发
2：解除
bit4-bit7：change rate（变化率）报警
0：无效
1：触发
2：解除	bit0-3: mute
0: 无效
1：静音(auto)
2: 静音(device)
3: 静音(app)
bit4-bit7:解除的触发源
0：无效
1：auto
2：device
3：app	其他历史记录，结构和历史记录1相同	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4d	10n（1条记录10个字节）	0-65535	-	
	
	
	
	
	-	0xAA55
门磁历史记录
删除

0x07

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	11-12	13-14
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_tag	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	删除	长度	历史记录对应tag	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x07	0x01	0x4f	-	0xAA55
查询个数

0x4e

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4e	0x00	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_num	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录数量	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4e	0x02	0-65535	-	0xAA55
查询数据

0x4f

send

每次最多查询50条

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15	16-17
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_start_idx	his_end_idx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录开始索引	历史记录结束索引	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4f	0x04	0-65535	0-65535	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-15	16	17	18	19	...	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his1_idx	his1_timestamp	his_byte0	his_byte1	his_byte2	his_byte3	hisx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	报警状态	长度	历史记录1的索引	历史记录1的时间戳	event
两bit表示一个事件
0-无效
1-触发
2-解除
bit0-1：From open to closed
bit2-3：From closed to open
bit4-5：Door left open
bit6-7：Door stayed closed	bit0-1：Vibration detection
bit2-3：Doorbell
bit4-5：Big button single press
bit6-7：Big button double press	skip-event
1bit表示一个跳过
0-无效
1-跳过
bit0: Single press
bit1: Double press
bit2: Open
bit3: Close
bit4: Vibration	bit0-3: mute
0: 无效
1：静音(auto)
2: 静音(device)
3: 静音(app)	其他历史记录，结构和历史记录1相同	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x4f	10n（1条记录10个字节）	0-65535	-	
	
	
	
	
	-	0xAA55
按键历史记录
删除

0x07

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10	11-12	13-14
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_tag	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	删除	长度	历史记录对应tag	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x07	0x01	0x7e	-	0xAA55
查询个数

0x7d

send

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x7d	0x00	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_num	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询个数	长度	历史记录数量	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x7d	0x02	0-65535	-	0xAA55
查询数据

0x7e

send

每次最多查询50条

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-13	14-15	16-17
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his_start_idx	his_end_idx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	查询数据	长度	历史记录开始索引	历史记录结束索引	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x7e	0x04	0-65535	0-65535	-	0xAA55

ack

字节偏移（byte）	0~1	2	3-4	5	6	7	8-9	10-11	12-15	16	17	18	19	...	2字节	2字节
字段名称	frame header	subdev type	len	trigger source	message id	T1	L1	his1_idx	his1_timestamp	his_byte0	his_byte1	his_byte2	his_byte3	hisx	crc16	frame end
字段说明	帧头	设备类型	长度(len后~crc16前)	触发源	消息编号	历史记录数据	长度	历史记录1的索引	历史记录1的时间戳	bit0-bit3：btn编号
bit4-bit7：screen编号
0：无效	bit0-bit3：
1、single press
2、double press
3、long press
0：无效	pad	bit0-3: mute
0: 无效
1：静音(auto)
2: 静音(device)
3: 静音(app)	其他历史记录，结构和历史记录1相同	crc校验(len后~crc16前)	帧尾
取值	0x55AA	xx	
	-	0x00~0xFF	0x7e	10n（1条记录10个字节）	0-65535	-	
	
	
	
	
	-	0xAA55


