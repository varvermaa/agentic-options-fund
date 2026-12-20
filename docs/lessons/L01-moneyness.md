---
id: lessons.L01
title: L01: Convert strikes to moneyness before using skew
owner: portfolio-manager
audience: [quant-researcher]
read_when: before changing an approach, or when something similar looks wrong
updated: 2026-12-20
summary: Divide strike by the price at the quote's time before comparing implied vols.
---
# L01 - 2026-12-20 - Convert strikes to moneyness before using skew
- Evidence: I read a $90 put at 83.5% IV as 90% moneyness and assumed +6 vol points of skew; the quotes imply about +3.
- Lesson: Always divide strike by the price at the quote's time.
- Action: Each snapshot keeps strike, price and timestamp together.
