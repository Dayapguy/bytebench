# Speed

CPU time on the hidden inputs, best of 5 runs of each, passing programs only (`python3 -m bytebench speed`). Times depend on the machine; compare within one run of this command. Below about 1 ms it is mostly process start-up.

## cube (1 input)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-opus-5.5 | notools-4 | 2.1 ms | 434 |
| 2 | claude-haiku-5.5 | notools-2 | 2.1 ms | 696 |
| 3 | claude-haiku-5.5 | notools-10 | 2.3 ms | 626 |
| 4 | claude-sonnet-5.5 | notools-2 | 2.4 ms | 458 |
| 5 | claude-sonnet-5.5 | notools-7 | 2.5 ms | 484 |
| 6 | claude-opus-5.5 | notools-3 | 2.5 ms | 448 |
| 7 | claude-haiku-5.5 | notools-8 | 3.5 ms | 756 |
| 8 | claude-sonnet-5.5 | notools-4 | 3.6 ms | 589 |
| 9 | claude-opus-5.5 | notools-6 | 3.6 ms | 443 |
| 10 | claude-haiku-5.5 | notools-6 | 3.6 ms | 622 |
| 11 | claude-opus-5.5 | main | 3.7 ms | 574 |
| 12 | claude-haiku-5.5 | notools-4 | 3.7 ms | 611 |
| 13 | claude-opus-5.5 | notools-2 | 3.7 ms | 421 |
| 14 | claude-sonnet-5.5 | main | 3.7 ms | 528 |
| 15 | claude-haiku-5.5 | notools-1 | 3.7 ms | 597 |
| 16 | claude-opus-5.5 | notools-1 | 3.7 ms | 452 |
| 17 | claude-haiku-5.5 | main | 3.9 ms | 847 |
| 18 | claude-opus-5.5 | notools-7 | 3.9 ms | 455 |
| 19 | claude-sonnet-5.5 | notools-8 | 4.0 ms | 531 |
| 20 | claude-haiku-5.5 | notools-9 | 4.1 ms | 947 |
| 21 | claude-opus-5.5 | notools-9 | 4.2 ms | 451 |
| 22 | claude-opus-5.5 | notools-8 | 4.5 ms | 414 |
| 23 | claude-sonnet-5.5 | notools-10 | 4.5 ms | 506 |
| 24 | claude-sonnet-5.5 | notools-9 | 4.9 ms | 433 |
| 25 | claude-sonnet-5.5 | notools-5 | 5.0 ms | 487 |
| 26 | claude-haiku-5.5 | notools-7 | 5.0 ms | 643 |
| 27 | claude-sonnet-5.5 | notools-3 | 5.2 ms | 512 |
| 28 | claude-haiku-5.5 | golf | 5.2 ms | 527 |
| 29 | claude-opus-5.5 | notools-5 | 10.3 ms | 468 |
| 30 | claude-sonnet-5.5 | golf | 19.3 ms | 337 |
| 31 | claude-opus-5.5 | golf | 20.3 ms | 207 |

## shaded (1 input)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-sonnet-5.5 | notools-4 | 11.0 ms | 794 |
| 2 | claude-opus-5.5 | notools-5 | 15.7 ms | 538 |
| 3 | claude-sonnet-5.5 | notools-2 | 19.0 ms | 816 |
| 4 | claude-sonnet-5.5 | golf | 21.2 ms | 608 |
| 5 | claude-sonnet-5.5 | notools-5 | 24.5 ms | 644 |
| 6 | claude-sonnet-5.5 | notools-6 | 27.4 ms | 688 |
| 7 | claude-sonnet-5.5 | main | 27.9 ms | 875 |
| 8 | claude-sonnet-5.5 | notools-3 | 28.1 ms | 954 |
| 9 | claude-opus-5.5 | notools-2 | 31.0 ms | 915 |
| 10 | claude-opus-5.5 | notools-7 | 31.5 ms | 673 |
| 11 | claude-opus-5.5 | main | 33.2 ms | 857 |
| 12 | claude-haiku-5.5 | notools-3 | 36.6 ms | 972 |
| 13 | claude-opus-5.5 | notools-10 | 38.4 ms | 703 |
| 14 | claude-opus-5.5 | notools-9 | 39.3 ms | 826 |
| 15 | claude-sonnet-5.5 | notools-7 | 40.2 ms | 801 |
| 16 | claude-sonnet-5.5 | notools-9 | 42.4 ms | 665 |
| 17 | claude-haiku-5.5 | notools-8 | 43.5 ms | 1394 |
| 18 | claude-sonnet-5.5 | notools-1 | 45.5 ms | 507 |
| 19 | claude-opus-5.5 | notools-3 | 47.0 ms | 565 |
| 20 | claude-haiku-5.5 | notools-1 | 51.2 ms | 832 |
| 21 | claude-opus-5.5 | notools-1 | 53.1 ms | 830 |
| 22 | claude-opus-5.5 | notools-4 | 56.4 ms | 524 |
| 23 | claude-sonnet-5.5 | notools-8 | 62.2 ms | 748 |
| 24 | claude-sonnet-5.5 | notools-10 | 73.0 ms | 611 |
| 25 | claude-haiku-5.5 | main | 92.3 ms | 992 |
| 26 | claude-haiku-5.5 | notools-4 | 103.4 ms | 1654 |
| 27 | claude-opus-5.5 | golf | 106.0 ms | 291 |
| 28 | claude-haiku-5.5 | golf | 285.9 ms | 636 |

## intro (1 input)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-opus-5.5 | main | 26.2 ms | 880 |
| 2 | claude-sonnet-5.5 | notools-4 | 80.2 ms | 697 |
| 3 | claude-sonnet-5.5 | golf | 81.0 ms | 399 |
| 4 | claude-sonnet-5.5 | notools-6 | 82.7 ms | 590 |
| 5 | claude-opus-5.5 | notools-9 | 83.3 ms | 695 |
| 6 | claude-opus-5.5 | notools-6 | 84.1 ms | 607 |
| 7 | claude-opus-5.5 | notools-7 | 84.2 ms | 585 |
| 8 | claude-opus-5.5 | notools-10 | 85.3 ms | 730 |
| 9 | claude-opus-5.5 | notools-5 | 85.6 ms | 608 |
| 10 | claude-opus-5.5 | notools-8 | 85.7 ms | 574 |
| 11 | claude-sonnet-5.5 | notools-5 | 86.1 ms | 654 |
| 12 | claude-opus-5.5 | notools-3 | 86.1 ms | 801 |
| 13 | claude-haiku-5.5 | golf | 86.3 ms | 897 |
| 14 | claude-haiku-5.5 | notools-2 | 86.5 ms | 892 |
| 15 | claude-haiku-5.5 | main | 86.6 ms | 897 |
| 16 | claude-sonnet-5.5 | notools-8 | 86.7 ms | 603 |
| 17 | claude-haiku-5.5 | notools-6 | 86.8 ms | 790 |
| 18 | claude-sonnet-5.5 | notools-2 | 87.0 ms | 723 |
| 19 | claude-sonnet-5.5 | main | 88.1 ms | 646 |
| 20 | claude-opus-5.5 | notools-4 | 88.1 ms | 692 |
| 21 | claude-haiku-5.5 | notools-4 | 88.3 ms | 1133 |
| 22 | claude-sonnet-5.5 | notools-1 | 88.5 ms | 756 |
| 23 | claude-haiku-5.5 | notools-1 | 90.1 ms | 1002 |
| 24 | claude-opus-5.5 | notools-1 | 90.5 ms | 668 |
| 25 | claude-sonnet-5.5 | notools-7 | 90.7 ms | 632 |
| 26 | claude-haiku-5.5 | notools-5 | 92.2 ms | 1337 |
| 27 | claude-sonnet-5.5 | notools-9 | 92.3 ms | 666 |
| 28 | claude-opus-5.5 | notools-2 | 92.8 ms | 741 |
| 29 | claude-sonnet-5.5 | notools-3 | 93.6 ms | 664 |
| 30 | claude-opus-5.5 | golf | 96.7 ms | 312 |
| 31 | claude-haiku-5.5 | notools-9 | 98.5 ms | 1033 |

## demo (1 input)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-sonnet-5.5 | main | 908.4 ms | 1570 |
| 2 | claude-haiku-5.5 | main | 953.1 ms | 3195 |
| 3 | claude-opus-5.5 | main | 1.04 s | 1941 |

## calc (8 inputs)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-opus-5.5 | notools-9 | 20.7 ms | 624 |
| 2 | claude-haiku-5.5 | agent-2 | 21.7 ms | 1005 |
| 3 | claude-sonnet-5.5 | notools-1 | 21.9 ms | 719 |
| 4 | claude-opus-5.5 | notools-8 | 22.4 ms | 626 |
| 5 | claude-opus-5.5 | agent-3 | 23.5 ms | 664 |
| 6 | claude-haiku-5.5 | agent-5 | 23.5 ms | 1166 |
| 7 | claude-opus-5.5 | notools-3 | 24.3 ms | 634 |
| 8 | claude-opus-5.5 | notools-4 | 24.4 ms | 620 |
| 9 | claude-opus-5.5 | notools-10 | 24.5 ms | 657 |
| 10 | claude-sonnet-5.5 | agent-5 | 24.6 ms | 756 |
| 11 | claude-haiku-5.5 | agent-1 | 26.0 ms | 1142 |
| 12 | claude-opus-5.5 | notools-7 | 26.1 ms | 697 |
| 13 | claude-sonnet-5.5 | notools-7 | 26.2 ms | 766 |
| 14 | claude-sonnet-5.5 | agent-2 | 26.6 ms | 662 |
| 15 | claude-opus-5.5 | notools-1 | 26.8 ms | 612 |
| 16 | claude-opus-5.5 | agent-1 | 27.0 ms | 645 |
| 17 | claude-sonnet-5.5 | notools-8 | 27.2 ms | 784 |
| 18 | claude-opus-5.5 | agent-2 | 27.6 ms | 614 |
| 19 | claude-opus-5.5 | notools-6 | 28.2 ms | 678 |
| 20 | claude-opus-5.5 | notools-2 | 28.5 ms | 713 |
| 21 | claude-haiku-5.5 | notools-7 | 28.7 ms | 1201 |
| 22 | claude-sonnet-5.5 | notools-4 | 29.3 ms | 760 |
| 23 | claude-haiku-5.5 | notools-6 | 29.4 ms | 828 |
| 24 | claude-haiku-5.5 | notools-1 | 29.6 ms | 927 |
| 25 | claude-sonnet-5.5 | notools-10 | 32.1 ms | 724 |
| 26 | claude-haiku-5.5 | notools-2 | 33.2 ms | 873 |
| 27 | claude-sonnet-5.5 | notools-9 | 34.9 ms | 780 |
| 28 | claude-haiku-5.5 | notools-3 | 37.3 ms | 910 |
| 29 | claude-opus-5.5 | notools-5 | 39.8 ms | 641 |
| 30 | claude-haiku-5.5 | notools-4 | 41.8 ms | 894 |
| 31 | claude-haiku-5.5 | notools-5 | 46.1 ms | 897 |
| 32 | claude-opus-5.5 | agent-4 | 55.3 ms | 612 |
| 33 | claude-haiku-5.5 | notools-9 | 63.8 ms | 968 |
| 34 | claude-haiku-5.5 | agent-4 | 68.5 ms | 910 |
| 35 | claude-sonnet-5.5 | notools-5 | 87.2 ms | 814 |
| 36 | claude-sonnet-5.5 | agent-3 | 88.3 ms | 643 |
| 37 | claude-haiku-5.5 | agent-3 | 102.1 ms | 783 |
| 38 | claude-sonnet-5.5 | agent-1 | 107.0 ms | 660 |
| 39 | claude-opus-5.5 | agent-5 | 111.5 ms | 613 |
| 40 | claude-haiku-5.5 | notools-8 | 162.7 ms | 1130 |
| 41 | claude-sonnet-5.5 | agent-4 | 1.62 s | 586 |

## lisp (8 inputs)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-sonnet-5.5 | lint-1 | 28.0 ms | 2222 |
| 2 | claude-sonnet-5.5 | lint-2 | 29.2 ms | 2605 |
| 3 | claude-haiku-5.5 | plus-1 | 31.8 ms | 3973 |
| 4 | claude-haiku-5.5 | plus-2 | 33.5 ms | 4165 |
| 5 | claude-haiku-5.5 | lint-1 | 34.5 ms | 4640 |

## churn (8 inputs)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-sonnet-5.6 | plus-1 | 2.94 s | 2479 |
| 2 | claude-opus-5.6 | plus-1 | 4.39 s | 1512 |

## json (8 inputs)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-sonnet-5.5 | lint-2 | 20.3 ms | 849 |
| 2 | claude-haiku-5.5 | static-5 | 20.3 ms | 1425 |
| 3 | claude-sonnet-5.5 | lint-3 | 22.0 ms | 980 |
| 4 | claude-sonnet-5.5 | agent-2 | 23.3 ms | 771 |
| 5 | claude-sonnet-5.5 | lint-1 | 23.4 ms | 767 |
| 6 | claude-haiku-5.5 | static-1 | 23.6 ms | 1392 |
| 7 | claude-haiku-5.5 | blind-3 | 23.7 ms | 1130 |
| 8 | claude-sonnet-5.5 | agent-3 | 23.9 ms | 899 |
| 9 | claude-haiku-5.5 | static-2 | 23.9 ms | 1586 |
| 10 | claude-haiku-5.5 | static-3 | 24.1 ms | 1603 |
| 11 | claude-haiku-5.5 | static-4 | 24.3 ms | 1528 |
| 12 | claude-haiku-5.5 | blind-4 | 24.3 ms | 1280 |
| 13 | claude-haiku-5.5 | blind-5 | 24.5 ms | 1382 |
| 14 | claude-haiku-5.5 | blind-2 | 25.0 ms | 1623 |
| 15 | claude-sonnet-5.5 | agent-1 | 25.1 ms | 994 |
| 16 | claude-haiku-5.5 | blind-1 | 25.1 ms | 1337 |

## render (24 inputs)

| Rank | Agent | Variant | Time | Size |
|---|---|---|---|---|
| 1 | claude-sonnet-5.5 | agent-1 | 138.3 ms | 3358 |
| 2 | claude-opus-5.5 | agent-1 | 177.4 ms | 2507 |
| 3 | claude-haiku-5.5 | nolabels-1 | 1.08 s | 6279 |
| 4 | claude-haiku-5.5 | labels-3 | 1.31 s | 3939 |
| 5 | claude-haiku-5.5 | nolabels-2 | 4.22 s | 4551 |
