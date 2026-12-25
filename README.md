# SECOND HALF AI V1

Ứng dụng Streamlit demo phân tích bóng đá:
- Lịch trận live / theo ngày từ API-Football.
- Thống kê, sự kiện, đội hình khi nhà cung cấp có.
- Truy vấn odds trước trận và live.
- 10 mô-đun phân tích theo quy tắc.
- Không tự động đặt cược.

## Chạy trên máy tính
```bash
pip install -r requirements.txt
streamlit run second_half_ai.py
```

## Chạy trên Streamlit Community Cloud
1. Upload `second_half_ai.py` và `requirements.txt` lên một repository GitHub mới.
2. Deploy repository bằng Streamlit Community Cloud.
3. Vào App settings > Secrets, thêm:
```toml
API_FOOTBALL_KEY = "YOUR_API_KEY"
```
4. Reboot app.

## Lưu ý quan trọng
- API-Football API key không được commit vào GitHub.
- Gói API có hạn mức và độ phủ theo giải đấu/nhà cái.
- Các xác suất trong V1 là heuristic thử nghiệm, chưa được huấn luyện hoặc backtest. Không dùng làm khuyến nghị đặt cược.
- Ứng dụng không đặt cược tự động.
