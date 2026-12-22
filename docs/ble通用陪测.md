


len	0xff	厂商id 2byte	sub type	tlv...	crc 1byte
xx	0xff	0xff 0xff	0	
	

ble测试

被测发送：tlv0(sid)

陪测回复：tlv0(sid)




ble透传

其他比如温湿度，需要在陪测设置环境温湿度。被测设备通过ble协议把采集到的温湿度传给陪测，陪测判断是否合法，回复ack

发送格式是：tlv0(sid) + tlv1+tlv2

回复格式是：tlv0(sid) +ack1+ack2

ack=0 表示合格

ack使用tag=0x03

sid用于标识陪测设备

被测发送的sid ：0xff 0xff mac 0x00 0x00

陪测发送的sid： 0xff 0xff mac 0x00 0x01


