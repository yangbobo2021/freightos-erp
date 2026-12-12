# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Curated city labels and approximate map anchors, never live ship positions."""

LIST = """
CNSHA 上海 Shanghai 121.49 31.23
CNSZX 深圳 Shenzhen 114.06 22.54
CNYTN 盐田 Yantian 114.28 22.56
CNSHK 蛇口 Shekou 113.91 22.48
CNNGB 宁波 Ningbo 121.55 29.87
CNXMN 厦门 Xiamen 118.09 24.48
CNTAO 青岛 Qingdao 120.38 36.07
CNTXG 天津新港 Xingang 117.72 39.0
CNTSN 天津 Tianjin 117.20 39.09
CNDLC 大连 Dalian 121.61 38.91
CNNSA 南沙 Nansha 113.59 22.72
CNCAN 广州 Guangzhou 113.26 23.13
CNLYG 连云港 Lianyungang 119.22 34.60
HKHKG 香港 Hong_Kong 114.17 22.32
TWKHH 高雄 Kaohsiung 120.30 22.63
KRPUS 釜山 Busan 129.07 35.18
JPTYO 东京 Tokyo 139.75 35.67
JPYOK 横滨 Yokohama 139.64 35.44
JPOSA 大阪 Osaka 135.50 34.69
SGSIN 新加坡 Singapore 103.82 1.35
MYPKG 巴生港 Port_Klang 101.39 3.00
THLCH 林查班 Laem_Chabang 100.89 13.09
VNSGN 胡志明市 Ho_Chi_Minh_City 106.63 10.82
VNHPH 海防 Haiphong 106.68 20.85
IDJKT 雅加达 Jakarta 106.84 -6.21
PHMNL 马尼拉 Manila 120.98 14.60
INNSA 那瓦舍瓦 Nhava_Sheva 72.95 18.95
INMAA 金奈 Chennai 80.27 13.08
LKCMB 科伦坡 Colombo 79.86 6.93
AEJEA 杰贝阿里 Jebel_Ali 55.03 25.01
SAJED 吉达 Jeddah 39.17 21.49
EGPSD 塞得港 Port_Said 32.30 31.26
DEHAM 汉堡 Hamburg 9.99 53.55
DEBRV 不来梅港 Bremerhaven 8.58 53.54
NLRTM 鹿特丹 Rotterdam 4.48 51.92
BEANR 安特卫普 Antwerp 4.40 51.22
FRLEH 勒阿弗尔 Le_Havre 0.11 49.49
GBFXT 费利克斯托 Felixstowe 1.35 51.96
GBSOU 南安普敦 Southampton -1.40 50.90
ESBCN 巴塞罗那 Barcelona 2.17 41.39
ESVLC 瓦伦西亚 Valencia -0.38 39.47
ITGOA 热那亚 Genoa 8.95 44.41
GRPIR 比雷埃夫斯 Piraeus 23.64 37.94
TRIST 伊斯坦布尔 Istanbul 28.98 41.01
PLGDN 格但斯克 Gdansk 18.65 54.35
USLAX 洛杉矶 Los_Angeles -118.24 34.05
USLGB 长滩 Long_Beach -118.19 33.77
USOAK 奥克兰港 Oakland -122.27 37.80
USSEA 西雅图 Seattle -122.33 47.61
USNYC 纽约 New_York -74.01 40.71
USSAV 萨凡纳 Savannah -81.09 32.08
USHOU 休斯敦 Houston -95.37 29.76
CAVAN 温哥华 Vancouver -123.12 49.28
CAMTR 蒙特利尔 Montreal -73.57 45.50
MXZLO 曼萨尼约 Manzanillo -104.32 19.05
BRSSZ 桑托斯 Santos -46.33 -23.96
CLSAI 圣安东尼奥 San_Antonio -71.61 -33.59
PECLL 卡亚俄 Callao -77.15 -12.06
ZADUR 德班 Durban 31.02 -29.86
ZACPT 开普敦 Cape_Town 18.42 -33.92
KEMBA 蒙巴萨 Mombasa 39.66 -4.04
NGLOS 拉各斯 Lagos 3.38 6.52
AUSYD 悉尼 Sydney 151.21 -33.87
AUMEL 墨尔本 Melbourne 144.96 -37.81
NZAKL 奥克兰 Auckland 174.76 -36.85
"""

PORTS = {}
for line in LIST.strip().splitlines():
    code, zh, en, lon, lat = line.split()
    PORTS[code] = {"zh": zh, "en": en.replace("_", " "), "lon": float(lon), "lat": float(lat)}
