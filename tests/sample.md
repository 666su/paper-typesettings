---
title: "A Scalable Coupled-Oscillator Array for Millimeter-Wave Sources"
title_cn: "面向毫米波源的可扩展耦合振荡器阵列"
authors:
  - name: "张三"
    affiliation: 1
    email: "zhangsan@univ.edu.cn"
  - name: "李四"
    affiliation: 2
    email: "lisi@univ.edu.cn"
affiliations:
  - id: 1
    dept: "电子信息学院"
    org: "某大学"
    city: "北京"
    country: "中国"
  - id: 2
    dept: "微电子学院"
    org: "某大学"
    city: "上海"
    country: "中国"
abstract: "This paper proposes a scalable coupled-oscillator array structure for high-frequency sources. Joint simulations with ADS and PSpice verify the feasibility of the proposed structure at millimeter-wave frequencies."
abstract_cn: "本文针对高频电子系统中的阵列化振荡器设计问题，提出一种可扩展的有源耦合振荡器阵列结构，并通过 ADS 与 PSpice 联合仿真验证其高频可行性。"
keywords: ["coupled oscillator", "millimeter-wave", "array structure", "THz"]
keywords_cn: ["耦合振荡器", "毫米波", "阵列结构", "太赫兹"]
clc: "TN752"
doccode: "A"
funding: "国家自然科学基金（No. 12345678）"
---

# 引言

近年来，随着毫米波和太赫兹技术的发展，高频振荡源在通信、雷达及传感系统中得到广泛应用。单个振荡器的输出功率有限，而通过阵列化可以实现功率合成与波束控制。已有研究表明，高频振荡器性能受寄生参数影响显著 [@ref1; @ref2]。

本文的其余部分安排如下：第 2 节给出结构设计；第 3 节给出仿真结果；第 4 节总结全文。

# 结构设计

提出的阵列由 $N$ 个有源耦合振荡器单元构成，相邻单元间通过耦合网络连接。其自由振荡频率为

$$ f_0 = \frac{1}{2\pi\sqrt{LC}} $$

当各单元频率一致且耦合相位满足锁定条件时，阵列输出可实现相干合成。锁定带宽由耦合强度决定：

$$ \Delta\omega = \frac{\omega_0}{2Q}\,\frac{K}{1+K} $$

其中 $Q$ 为品质因数，$K$ 为耦合系数。

## 耦合网络

### 单元电路

每个单元采用共源极交叉耦合结构，提供负阻以补偿谐振回路的损耗。

# 仿真结果

图 1 给出了阵列在 30 GHz 附近的输出频谱，可以看出各单元锁定于同一频率。

![阵列输出频谱](figures/result.svg)

主要仿真参数汇总于表 1。

| 参数 | 数值 | 单位 |
|------|------|------|
| 单元数 $N$ | 4 | — |
| 振荡频率 $f_0$ | 30 | GHz |
| 相位噪声(1 MHz) | −112 | dBc/Hz |

: 阵列主要仿真参数

# 结论

本文提出了一种可扩展的有源耦合振荡器阵列结构。仿真结果表明，该结构在毫米波频段可实现稳定的相干输出，验证了方案的可行性。
