# Graph Engineer và kỹ thuật dữ liệu đồ thị

## Graph Engineer là gì?
Graph Engineer (kỹ sư đồ thị dữ liệu, đôi khi là Knowledge Graph Engineer) thường là người xây dựng và vận hành hệ thống lưu và truy vấn thực thể cùng quan hệ giữa chúng. Chức danh không có phạm vi cố định: một nhóm có thể tập trung vào cơ sở dữ liệu đồ thị, nhóm khác tập trung vào knowledge graph hoặc ontology.

Công việc thường gồm thiết kế node (thực thể), edge (quan hệ) và thuộc tính; chuyển dữ liệu từ bảng, tệp hay API thành đồ thị; xử lý định danh và trùng lặp; kiểm tra chất lượng; viết và tối ưu truy vấn. Neo4j dùng mô hình property graph và Cypher là một ví dụ, không phải yêu cầu bắt buộc của nghề.

Ví dụ: thiết kế đồ thị Khách hàng → Đặt → Đơn hàng → Chứa → Sản phẩm, đồng bộ từ hệ thống giao dịch, rồi truy vấn các sản phẩm thường xuất hiện cùng nhau. Sản phẩm bàn giao có thể là mô hình đồ thị, pipeline nạp dữ liệu, kiểm thử và truy vấn.

## Graph Engineer khác Data Engineer và Graph Data Scientist thế nào?
Data Engineer thường chịu trách nhiệm pipeline, kho dữ liệu và chất lượng dữ liệu chung. Graph Engineer cũng có thể xây pipeline nhưng chuyên sâu vào mô hình quan hệ nhiều bước, định danh thực thể và truy vấn đồ thị. Graph Data Scientist thường tập trung phân tích mạng hoặc dùng thuật toán trên đồ thị, ví dụ tìm cộng đồng và tính centrality. Một người có thể làm cả các phần này tùy nhóm.

Tham khảo: https://neo4j.com/docs/getting-started/graph-database/
Tham khảo: https://neo4j.com/docs/getting-started/gds/
