1. 基于以下算法写一个单细胞数据分析的多胞率分析的skill.md 

   - DoubletDecon
   - scDblFinder
   - Scrublet 
   - cxds
   - bcds
   - hybrid
   - DoubletDetection
   - DoubletFinder
   - Solo

2. 参考当前文件夹文献参考和https://bioconductor.org/books/3.23/OSCA.advanced/doublet-detection.html
3. 只针对单样本
4. RNA-only
5. 可以根据数据分布估计合适的阈值expected doublet rate
6. Solo只在GPU环境运行，仅 CUDA
7. 输出:Predicted Doublet Rate（每个方法一个数), 并排报告，不融合
8. 输入：raw counts
9. n_input > 20000 不运行DoubletDecon