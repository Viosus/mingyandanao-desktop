7-Zip 解压程序（随「明言大脑电脑版」一起安装，用来打开 rar、7z 压缩包）
================================================================

这个目录里的程序不是明之言写的，是 7-Zip（作者 Igor Pavlov），按它自己的许可证随本程序一起发：

  7z.exe、7z.dll
      7-Zip 26.06（Windows 64 位，从官方安装包里原样取出，未改）
      许可证：GNU 宽通用公共许可证 2.1 版或更高版本（LGPL），7z.dll 里有一部分带「unRAR 许可证限制」，
      另有几段 BSD 许可证；全文见 License.txt（官方原文）
      源码：source/7z2606-src.7z
      主页：https://www.7-zip.org/

  linux/7zzs
      7-Zip 26.06 的 Linux 版（网页版服务器用；静态链接，原样未改），许可证见 linux/License.txt

「明言大脑电脑版」只是按命令行调用 7z.exe 把压缩包解到一个文件夹里再读，
不与它链接、也没有修改它。你可以按它的许可证自由使用、复制、修改和再分发它。

The programs in this directory are 7-Zip by Igor Pavlov, distributed with this
application unmodified under their own license:
  - 7-Zip 26.06 (7z.exe, 7z.dll): GNU LGPL 2.1 or later; parts of 7z.dll carry the
    unRAR license restriction; some code is BSD licensed. See License.txt.
  - 7-Zip 26.06 for Linux (linux/7zzs): see linux/License.txt.
  - Corresponding source: source/7z2606-src.7z
The application only runs 7z.exe as a separate program and exchanges files with it.
