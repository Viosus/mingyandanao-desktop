# -*- coding: utf-8 -*-
"""阿里云 RDS 的地区 CA：连公司数据库时用它验服务器的证书（2026-11-09 安全评估第二期 B8）。

原先 `dbapi.connect_mysql` 没配 `ssl_ca` 时只加密、**不验证书**（PyMySQL 的 `verify_mode = CERT_NONE`）：
网络路上的人冒充数据库就能拿到这台机器的库口令（MySQL 8 的 caching_sha2 在 TLS 里交的是明文口令），
再读写全部订单。现在只要主机是阿里云 RDS（`.rds.aliyuncs.com`，下发的 db.yaml 只许这种主机），
就照这里的 CA 验证书、并核主机名。

**这两张是怎么来的**：RDS 用的是阿里云自己的 CA（ApsaraDB Root CA → 各地区 CA → 实例证书），不在 certifi 里；
根证书只在 RDS 控制台「数据安全性 → SSL → 下载 CA 证书」里给（没有公开地址），服务器握手时只交实例证书与地区 CA。
所以钉的是地区 CA（`VERIFY_X509_PARTIAL_CHAIN`，不要求链到根）：2026-11-09 从开发机（公网）与公司 ECS（阿里云上海）
两条路各连一次两家的 RDS（`openssl s_client -starttls mysql`），取到的地区 CA 指纹逐字相同：

| 地区 | 用的厂 | SHA-256 指纹 | 有效期到 |
|---|---|---|---|
| cn-beijing | 锦绣前程 | `C8:79:26:E0:C6:60:5B:04:76:C4:DA:97:5F:95:A6:CD:12:32:45:C7:0F:D9:A3:B0:7E:A7:4D:26:EF:24:21:9D` | 2029-01-27 |
| shanghai | 明之言测试版 | `13:58:E1:97:9D:D9:24:25:03:05:2E:8A:36:F9:B5:0B:16:98:F1:72:9B:24:74:D8:EE:29:06:F1:4D:A4:58:21` | 2036-03-17 |

**要知道的**：
- **有效期不看**（`dbapi._NO_CHECK_TIME`，同日复核后加）：实例证书一年一张、要在控制台手工续，漏续、本机日期不对都不会让连接断；
  签名与主机名照验。所以真正会让所有电脑连不上库的只剩一种：**阿里云换了签实例证书的地区 CA**（续证书时用了新的那张）。
  北京那张 2029-01-27 到期，到期前后续证书多半就换了——到时照上面两条路各取一次新的、指纹对上了加进来；
  更省事的是让用户从 RDS 控制台下载 CA 包（里面有 ApsaraDB Root CA），把根证书钉进来，以后地区 CA 怎么换都认。
  还没发版就撞上了：服务器下发的 db.yaml 写 `ssl_ca_pem`（新那张地区 CA 的原文），各机点「刷新配置」。
- 实例证书的「受保护地址」要是**外网地址**（客户端连的就是它，证书上的主机名照它核）；换成内网地址，主机名就对不上。
- **新开一家在别的地区的厂**：这里没有它那个地区的 CA，连库会说「证书验不过」。不用发版——在它的 db.yaml 里写
  `ssl_ca_pem:`（那个地区 CA 的 PEM 原文，多加的信任点，`dbapi` 认），或者下一版把它加进下面这份名单。
- 这两张证书的 basicConstraints 没标 critical，Python 3.13 起缺省的 `VERIFY_X509_STRICT` 会拒，所以那一位要清掉
  （签名、主机名照查）。实测：开严格模式两家都连不上，清掉之后两家都走到「账号不存在」那一步（证书验过了）。
"""
from __future__ import annotations

#: 锦绣前程那台（cn-beijing）的地区 CA
BEIJING = """\
-----BEGIN CERTIFICATE-----
MIIFzTCCA7WgAwIBAgIBUTANBgkqhkiG9w0BAQsFADBxMQswCQYDVQQGEwJDTjER
MA8GA1UECBMIWmhlSmlhbmcxETAPBgNVBAcTCEhhbmdaaG91MRAwDgYDVQQKEwdB
bGliYWJhMQ8wDQYDVQQLEwZBbGl5dW4xGTAXBgNVBAMTEEFwc2FyYURCIFJvb3Qg
Q0EwHhcNMTkwMTMwMTgzNTAzWhcNMjkwMTI3MTgzNTAzWjB+MQswCQYDVQQGEwJD
TjERMA8GA1UECBMIWmhlSmlhbmcxETAPBgNVBAcTCEhhbmdaaG91MRAwDgYDVQQK
EwdBbGliYWJhMQ8wDQYDVQQLEwZBbGl5dW4xJjAkBgNVBAMTHUFwc2FyYURCIGNu
LWJlaWppbmcgcmVnaW9uIENBMIICIjANBgkqhkiG9w0BAQEFAAOCAg8AMIICCgKC
AgEAvLJUCiKF/ZdfpP5W2U4nSFQiTpyYxBzwRtXjKO3BI8+XqWPsQh9SWXNwK7Pk
cqigi7hNFIJEHFIaKwUfZwH16EybT5+anUHtcbiyB2rYQ6uUEex0yotbOXg8Efwh
/6tmu5F+r/RjSTgidyNyV02xRSL+FbhSPaSyvi0pt2ijRkKFt42y9RyKyN/vnP3a
YK8U2AvUtuEme9VIIqBHfdyYfliv6hSwhGc02X6eistodb5JH2sTa5Y5/vVBC1hr
ZkBrCnwSWg5LU7NKKU/XJXU53svClZ02D1o+yIVDiisux1UiTPIzTbWYVd0eX1Zj
+YofO3Z7liMXssJR1FaC4Jkhy5qkjBOaJL+XwqIPm8mrIfP5IPugLHFg5Y9tYTAw
11Aoy6fz/Z4ZKZdEY9Zeqd5EqFVVcTNwwviQV0wkhnEmeI4TNoWR1Iyxiss89DYb
FawWTSfvK0bSI4OI9HJ2p7/F1vfk4KzOJsV7Brvw+Eh++uMZQBAQBdZr0esOMG6Y
WjhSJ14Ft3TBAb2K6BQClxPkty5gtlugXV3KPaGCmIczAX3vQ90LgZvEwoN47wQV
MYw5ADtOTwHi7CluFNdfJst0M8gZbM6I+8ldeleLnYORM657GFj/umn8pkiG3MZM
k+bUGbR91NkgwbfmM70m/GfsyHXgmGULbDwjGc/ZZWN+DKECAwEAAaNjMGEwDgYD
VR0PAQH/BAQDAgEGMA8GA1UdEwQIMAYBAf8CAQAwHQYDVR0OBBYEFNfC5E51Upt/
mb2hnrB7b1qbV5xgMB8GA1UdIwQYMBaAFH/W7Vwc7vFiw55IFVVNAbGM21MNMA0G
CSqGSIb3DQEBCwUAA4ICAQASPHxLUPdcIQtmWZNVibUYj5JL0dang1WE3HsuXrre
gPC1EVnPcoImVDPSHSjhxluJ3EicBvjqTiHTzn+IjvVfMdFB2Qgb60Ni+Fd+MSsi
GzxARwkEwbXjK/B8sqid/ZORTn5ZbaAFnnUL405RHlK724zeiGIs2OH/pjvgssuj
IR9OyDA1oc8fwFp10nrCCcGTo4i2KO7IYuiiOBJ9p763sNaYtHQivrG7lLX2vd7j
+RRqis7miHa3tIJ1nHGlvYWoSjtUH134vhqcnvxCfNBen7Kyyl7M3UYc/kCFZ/Jv
3wDKcFVePXnUXB4wFAxEBRYGq0yOkBY6z9qwzTI2Mjq3WsrIcO9xLgSNvQxBNd8F
v3qightZAXWrY7yD4NWEK8um553G+wmPg9eM54Nz681e8va7Qe9/vmfMlfeSkkQd
OxDd02r36Ohysdd5Z1dwRe40wo8gVhnKdBfC9qQc4SAXl2jzadTZnuAPkrH1G/ns
tMiAee3A7vLe9ZHtAMnSI1oLm70QomvHEiRZ6cYCkx3+72vrfwOPE5gYjsVQ98Ml
xCT5YEe2ZcuY/rSfjBaFHMxubm/bHptVjQEmviHf+5cLp1BdYax+nJV2ZFrVdVZP
hiuBVX/HE2ezT4f/L0mmV8V5dr+LF0o8IUo6fggO2F4/10Z+JH8dC9hj+/jq11vo
uw==
-----END CERTIFICATE-----
"""

#: 明之言测试版那台（cn-shanghai）的地区 CA
SHANGHAI = """\
-----BEGIN CERTIFICATE-----
MIIFzDCCA7SgAwIBAgICAJkwDQYJKoZIhvcNAQELBQAwcTELMAkGA1UEBhMCQ04x
ETAPBgNVBAgTCFpoZUppYW5nMREwDwYDVQQHEwhIYW5nWmhvdTEQMA4GA1UEChMH
QWxpYmFiYTEPMA0GA1UECxMGQWxpeXVuMRkwFwYDVQQDExBBcHNhcmFEQiBSb290
IENBMB4XDTI2MDMyMDA1NTAwN1oXDTM2MDMxNzA1NTAwN1owfDELMAkGA1UEBhMC
Q04xETAPBgNVBAgTCFpoZUppYW5nMREwDwYDVQQHEwhIYW5nWmhvdTEQMA4GA1UE
ChMHQWxpYmFiYTEPMA0GA1UECxMGQWxpeXVuMSQwIgYDVQQDExtBcHNhcmFEQiBz
aGFuZ2hhaSByZWdpb24gQ0EwggIiMA0GCSqGSIb3DQEBAQUAA4ICDwAwggIKAoIC
AQDfb7oLxudgI/UCvG4dgvu0VWZTKIU2u3MZcOi0Qua+Q/js5UstjnTLk65tMsTs
imuIi6uJSpafIMzpW4zQFZvqb9WKC0g/rm2/HAtLNE5VmtCY8ML0J1nDL5vleXOc
c0SaNDFoZZgdroUu99V1DYonlOcUMmsxQAR4dTeJIMMVJ/DYljvTJpkc0UtFwqxV
YiYLtZ5lIjn6zSq0REa6tCzldfXQqBkHUuIyxJEVBSyHbjfTL/H+qbVn5GSjbmE8
2YLIY0e7d5fBL7hybmd4EeHFBkGA7hYap3RF+8NsyJKhQ6Ko/aki6bnGOXXRnvLt
Aelyb/SqoQD3hB7aofyqjOxwToGo+RXOctBcvogwc7TdWMo3ENI2j3hAxjRynOK2
VAYI8DWsYv437wbEiKDjrygtB10qyaP0V82mKTC00Ps9sXsYzZ9bYmGwisGSeYKF
NiaCzilPsZBsmxc3jwYMUpjUFiEckdxPosU/jC0l4tWa9zm6Vn9NmRWeNBLsQMV6
42jl9SmjVfPgfFuqmVyNNMifYMPl6Py6cel03uabP7AOyBRpFI0BdA12MsBtYzER
5KEd9omVdgav6aMwB3G72XRDbwgcbz0w6kxWH5O0ea8B5Hxzy84le614P2tM8Z/n
p7oOu0+qTzNVSMzjHgjpYkJNuY9gfBDkkcNSQ8PmwbiPtwIDAQABo2MwYTAOBgNV
HQ8BAf8EBAMCAQYwDwYDVR0TBAgwBgEB/wIBADAdBgNVHQ4EFgQUkRrXzyEiH956
qjAGAPA50+JR+PkwHwYDVR0jBBgwFoAUf9btXBzu8WLDnkgVVU0BsYzbUw0wDQYJ
KoZIhvcNAQELBQADggIBAIpGVPhIxLeGtiJ5O+gQi3JdgfVipAWuhYHArx/VqHkn
c2WlV6v8o7c70su4hSaWklaP5fOdW/OMucWmYC/3IjkRjdT/zsUmvquk6dHEWbvd
bYXInhgI/baq14izcD3qLHHNdr9Uf7gPcgkYzXrDKq3uyhPMqgJuF1tWDNrhBxRi
jLBEX39q72oVwVNKyKKN0EEqWsEkiEjcp3PDaIt3tQtuvVuehRUQZ2qzGBRheq1P
yoThy9lxeVAEaeOWFxkqXy+tgbHCfn77RcUGV2BRSfJMZCx4amz5NYsb6yZeyj9P
GOUEOtlb4YU1lce8/Xflo48Ch/dlq+RgXjVnnjKklNqaRb6YM+pumC/mpfAhy/ls
UtkSNyWtp4/bLvcOr6RV2H7XNAC36+PxURz72+WVv4dhQ4FNjWtapDo/pZvVOqS1
pG6b0GltUPk16xPvaEGcEgyzLKlzLgA2i58EkVAUF+KcmedLZfL9+PLHEdlkZfk9
C7q2UYFisbd+MVA/gSjww8NNLOZkmB6C8RCDyvMcQx9Qz09yT1HEy5T2atV6gEAU
R8KoQT6/w6dxvSOstccLa00uSejuXfi0Ybw+stL0UWgJ3Gf3QLUGg4dwkiduxCDt
pEGUin9mrIeOMHT22GB0sXwB3ZDeYNbS/BvSpndQ5fS+1LF/g/M3BoBg2C3yS6YA
-----END CERTIFICATE-----
"""

#: 连 RDS 时信任的全部 CA（拼成一串交给 `ssl.create_default_context(cadata=...)`）
PINNED = BEIJING + SHANGHAI
