"""Cơ sở dữ liệu thuốc thông dụng (thông tin tham khảo chung, KHÔNG thay thế tờ hướng dẫn sử dụng).

Dữ liệu có cấu trúc: tra cứu chính xác bằng tên, khác với RAG (văn bản tự do).
Nguồn tham khảo: Dược thư Quốc gia Việt Nam, tờ hướng dẫn sử dụng thuốc, WHO Model Formulary.
"""

DRUGS: dict[str, dict] = {
    "paracetamol": {
        "names": ["paracetamol", "acetaminophen", "panadol", "efferalgan", "hapacol", "tylenol"],
        "group": "Giảm đau, hạ sốt (không thuộc nhóm NSAID)",
        "uses": "Giảm đau nhẹ đến vừa (đau đầu, đau răng, đau cơ), hạ sốt.",
        "otc": True,
        "dose_note": "Người lớn thường dùng 500 mg–1 g mỗi lần, cách nhau ít nhất 4–6 giờ; không quá 4 g/ngày "
        "(thấp hơn ở người uống rượu, bệnh gan, cân nặng thấp). Trẻ em dùng theo cân nặng (thường 10–15 mg/kg/lần) "
        "- phải theo hướng dẫn của bác sĩ/dược sĩ.",
        "warnings": [
            "Quá liều gây tổn thương gan nghiêm trọng, có thể tử vong; triệu chứng ban đầu có thể rất nhẹ.",
            "Kiểm tra các thuốc cảm cúm phối hợp khác vì nhiều loại cũng chứa paracetamol (dễ dùng trùng).",
            "Thận trọng ở người bệnh gan, nghiện rượu.",
        ],
        "interactions": ["Rượu (tăng độc gan)", "Warfarin (dùng kéo dài liều cao có thể tăng tác dụng chống đông)"],
    },
    "ibuprofen": {
        "names": ["ibuprofen", "advil", "brufen", "gofen"],
        "group": "Thuốc chống viêm không steroid (NSAID)",
        "uses": "Giảm đau, hạ sốt, chống viêm (đau cơ xương khớp, đau bụng kinh, đau răng).",
        "otc": True,
        "dose_note": "Người lớn thường 200–400 mg mỗi 6–8 giờ, uống sau ăn; không tự dùng quá 1.200 mg/ngày khi không có chỉ định.",
        "warnings": [
            "Có thể gây viêm loét, xuất huyết dạ dày; tránh khi có tiền sử loét dạ dày.",
            "Thận trọng với bệnh thận, suy tim, tăng huyết áp, hen nhạy cảm aspirin.",
            "Tránh dùng ở 3 tháng cuối thai kỳ.",
            "Không khuyến cáo khi nghi sốt xuất huyết (tăng nguy cơ chảy máu) - dùng paracetamol thay thế.",
        ],
        "interactions": ["Aspirin, NSAID khác", "Thuốc chống đông (warfarin...)", "Thuốc hạ áp (ức chế men chuyển, lợi tiểu)", "Corticoid"],
    },
    "aspirin": {
        "names": ["aspirin", "acetylsalicylic", "aspegic"],
        "group": "NSAID / thuốc chống kết tập tiểu cầu (liều thấp)",
        "uses": "Liều thấp: phòng ngừa biến cố tim mạch theo chỉ định bác sĩ. Liều cao: giảm đau, hạ sốt (ít dùng hiện nay).",
        "otc": True,
        "dose_note": "Liều dùng phụ thuộc mục đích; aspirin liều thấp phòng tim mạch chỉ dùng khi bác sĩ chỉ định.",
        "warnings": [
            "Không dùng cho trẻ em và thanh thiếu niên dưới 16 tuổi bị sốt/nhiễm virus (nguy cơ hội chứng Reye).",
            "Tăng nguy cơ chảy máu, loét dạ dày.",
            "Không dùng khi nghi sốt xuất huyết.",
        ],
        "interactions": ["Thuốc chống đông", "NSAID khác (ibuprofen có thể giảm tác dụng bảo vệ tim của aspirin)", "Rượu"],
    },
    "amoxicillin": {
        "names": ["amoxicillin", "amoxicilin", "augmentin", "amoxicillin clavulanate", "clamoxyl"],
        "group": "Kháng sinh nhóm beta-lactam (penicillin)",
        "uses": "Điều trị nhiễm khuẩn (đường hô hấp, tai mũi họng, tiết niệu...) theo chỉ định của bác sĩ.",
        "otc": False,
        "dose_note": "Thuốc kê đơn - dùng đúng liều và đủ thời gian theo đơn bác sĩ, không tự ý ngừng sớm.",
        "warnings": [
            "Không dùng cho người dị ứng penicillin (có thể gây phản vệ).",
            "Kháng sinh không có tác dụng với cảm cúm/virus; lạm dụng gây kháng kháng sinh.",
            "Tác dụng phụ thường gặp: tiêu chảy, phát ban.",
        ],
        "interactions": ["Methotrexate", "Warfarin", "Allopurinol (tăng phát ban)"],
    },
    "loratadine": {
        "names": ["loratadine", "loratadin", "clarityne", "cetirizine", "zyrtec", "fexofenadine", "telfast"],
        "group": "Kháng histamin H1 thế hệ 2 (ít gây buồn ngủ)",
        "uses": "Viêm mũi dị ứng, mày đay, ngứa do dị ứng.",
        "otc": True,
        "dose_note": "Loratadine người lớn thường 10 mg x 1 lần/ngày; cetirizine 10 mg/ngày (có thể gây buồn ngủ nhẹ).",
        "warnings": [
            "Không dùng thay thế điều trị cấp cứu khi có phản vệ (khó thở, sưng môi họng) - gọi 115.",
            "Thận trọng ở người suy gan, suy thận; phụ nữ có thai hỏi ý kiến bác sĩ.",
        ],
        "interactions": ["Rượu và thuốc an thần (tăng buồn ngủ, nhất là với cetirizine)"],
    },
    "oresol": {
        "names": ["oresol", "ors", "ors", "dung dịch bù nước", "hydrite"],
        "group": "Dung dịch bù nước và điện giải đường uống",
        "uses": "Bù nước khi tiêu chảy, nôn, sốt cao, ra nhiều mồ hôi.",
        "otc": True,
        "dose_note": "Pha ĐÚNG lượng nước ghi trên gói (thường 1 gói/200 ml hoặc 1 lít tuỳ loại); uống từng ngụm nhỏ; "
        "dung dịch đã pha chỉ dùng trong 24 giờ.",
        "warnings": [
            "Pha sai tỉ lệ (quá đặc) có thể gây rối loạn điện giải nguy hiểm, nhất là ở trẻ nhỏ.",
            "Không thay bằng nước ngọt, nước tăng lực.",
            "Đi khám ngay nếu trẻ lừ đừ, không uống được, nôn liên tục, phân có máu, không đi tiểu.",
        ],
        "interactions": [],
    },
    "omeprazole": {
        "names": ["omeprazole", "omeprazol", "esomeprazole", "nexium", "pantoprazole", "lansoprazole"],
        "group": "Ức chế bơm proton (PPI) - giảm tiết acid dạ dày",
        "uses": "Trào ngược dạ dày thực quản, viêm loét dạ dày tá tràng, phối hợp diệt H. pylori.",
        "otc": False,
        "dose_note": "Thường uống trước bữa ăn sáng 30–60 phút; liều và thời gian theo chỉ định bác sĩ.",
        "warnings": [
            "Dùng kéo dài có thể giảm hấp thu vitamin B12, magie, tăng nguy cơ loãng xương.",
            "Đi khám nếu có dấu hiệu báo động: nuốt khó, sụt cân, nôn ra máu, phân đen.",
        ],
        "interactions": ["Clopidogrel (giảm tác dụng, nhất là omeprazole/esomeprazole)", "Methotrexate", "Một số thuốc kháng nấm, kháng virus HIV"],
    },
    "metformin": {
        "names": ["metformin", "glucophage", "panfor"],
        "group": "Thuốc điều trị đái tháo đường týp 2 (nhóm biguanide)",
        "uses": "Kiểm soát đường huyết ở người đái tháo đường týp 2.",
        "otc": False,
        "dose_note": "Thuốc kê đơn; thường uống cùng hoặc ngay sau bữa ăn để giảm tác dụng phụ tiêu hoá.",
        "warnings": [
            "Tác dụng phụ hay gặp: buồn nôn, tiêu chảy, đầy bụng (thường giảm dần).",
            "Hiếm gặp nhưng nguy hiểm: nhiễm toan lactic - nguy cơ cao khi suy thận, uống nhiều rượu.",
            "Có thể cần tạm ngưng trước khi chụp cản quang hoặc phẫu thuật - theo chỉ định bác sĩ.",
        ],
        "interactions": ["Rượu", "Thuốc cản quang chứa iod", "Corticoid (tăng đường huyết)"],
    },
    "amlodipine": {
        "names": ["amlodipine", "amlodipin", "amlor", "norvasc"],
        "group": "Thuốc hạ huyết áp nhóm chẹn kênh canxi",
        "uses": "Tăng huyết áp, đau thắt ngực.",
        "otc": False,
        "dose_note": "Thuốc kê đơn, thường 1 lần/ngày vào giờ cố định; không tự ý ngừng thuốc khi huyết áp đã ổn.",
        "warnings": ["Tác dụng phụ: phù mắt cá chân, đỏ bừng mặt, đau đầu, chóng mặt.", "Đứng dậy từ từ nếu bị chóng mặt."],
        "interactions": ["Simvastatin liều cao", "Bưởi chùm (grapefruit) có thể làm tăng nồng độ thuốc", "Thuốc hạ áp khác"],
    },
    "vitamin c": {
        "names": ["vitamin c", "acid ascorbic", "ascorbic"],
        "group": "Vitamin",
        "uses": "Bổ sung khi thiếu hụt; phần lớn người ăn đủ rau quả không cần bổ sung.",
        "otc": True,
        "dose_note": "Nhu cầu người lớn khoảng 75–90 mg/ngày; giới hạn trên khuyến cáo 2.000 mg/ngày.",
        "warnings": ["Liều cao kéo dài có thể gây tiêu chảy, tăng nguy cơ sỏi thận oxalat.",
                     "Bằng chứng cho thấy vitamin C không phòng ngừa được cảm lạnh ở đa số người."],
        "interactions": [],
    },
}


def find_drug(query: str) -> tuple[str, dict] | None:
    q = query.lower().strip()
    for key, info in DRUGS.items():
        if q == key or any(q == n or n in q or (len(q) >= 4 and q in n) for n in info["names"]):
            return key, info
    return None
