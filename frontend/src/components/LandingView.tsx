import './landing.css'

// Trang giới thiệu, hiện khi người dùng chưa đăng nhập.
// Hai nút ở góc phải là liên kết #dang-nhap / #dang-ky, App.tsx đọc hash để mở màn hình tương ứng.

function Mic({ size = 20 }: { size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  )
}

export default function LandingView() {
  return (
    <div className="landing">
      <header className="ld-header">
        <div className="ld-wrap ld-bar">
          <a className="ld-brand" href="#dau-trang">
            <span className="logo" aria-hidden="true">✚</span>
            <b>Trợ lý Sức khoẻ</b>
          </a>
          <nav className="ld-nav" aria-label="Các phần của trang">
            <a href="#tinh-nang">Tính năng</a>
            <a href="#cach-dung">Cách dùng</a>
            <a href="#an-toan">An toàn</a>
          </nav>
          <div className="ld-account">
            <a className="ld-btn quiet" href="#dang-nhap">Đăng nhập</a>
            <a className="ld-btn solid" href="#dang-ky">Đăng ký</a>
          </div>
        </div>
      </header>

      <main id="dau-trang">
        <section className="ld-hero">
          <div className="ld-wrap ld-hero-grid">
            <div className="ld-hero-text">
              <h1>Đi khám về, kể một câu là ghi xong sổ</h1>
              <p>
                Trợ lý Sức khoẻ ghi lại lần khám của cả nhà, nhắc giờ uống thuốc và ngày tái khám qua email, trả lời câu
                hỏi sức khoẻ kèm nguồn tài liệu.
              </p>
              <div className="ld-actions">
                <a className="ld-btn light big" href="#dang-ky">Tạo tài khoản</a>
                <a className="ld-btn outline big" href="#cach-dung">Xem cách dùng</a>
              </div>
            </div>

            {/* Màu trong câu nói khớp với màu của dòng tương ứng trong sổ */}
            <figure className="ld-demo" aria-label="Ví dụ: một câu nói được chuyển thành lần khám trong sổ">
              <div className="ld-speech">
                <span className="ld-mic"><Mic /></span>
                <p>
                  “<mark className="c-visit">Ngày 21/12 khám viêm họng</mark>, uống{' '}
                  <mark className="c-med">amoxicillin sáng tối sau ăn trong 7 ngày</mark>, hẹn{' '}
                  <mark className="c-follow">tái khám ngày 30/12</mark>.”
                </p>
              </div>
              <div className="ld-record">
                <div className="ld-record-title">Sổ khám bệnh của Mẹ</div>
                <dl>
                  <div className="c-visit">
                    <dt>Ngày khám</dt>
                    <dd>21/12, viêm họng</dd>
                  </div>
                  <div className="c-med">
                    <dt>Uống thuốc</dt>
                    <dd>Amoxicillin, 07:00 và 20:00, sau ăn, đến 27/12</dd>
                  </div>
                  <div className="c-follow">
                    <dt>Tái khám</dt>
                    <dd>30/12, có email nhắc trước một ngày</dd>
                  </div>
                </dl>
              </div>
            </figure>
          </div>
        </section>

        <section className="ld-section" id="tinh-nang">
          <div className="ld-wrap">
            <div className="ld-row">
              <div className="ld-copy">
                <h2>Hỏi về sức khoẻ, thấy rõ câu trả lời lấy từ đâu</h2>
                <p>
                  Trợ lý tra trong kho tài liệu y khoa rồi mới trả lời, và ghi nguồn ngay bên dưới. Câu trả lời có tính đến
                  tuổi, bệnh nền và dị ứng trong hồ sơ của người bạn đang hỏi giúp.
                </p>
              </div>
              <div className="ld-chat">
                <p className="ld-q">Con tôi 2 tuổi sốt 39 độ, tôi nên làm gì?</p>
                <div className="ld-a">
                  <p>
                    Cho bé mặc thoáng, uống nhiều nước và lau người bằng khăn ấm. Đưa bé đi cấp cứu ngay nếu bé co giật, li bì
                    khó đánh thức hoặc khó thở.
                  </p>
                  <span className="ld-source">Nguồn: Sốt ở trẻ em</span>
                </div>
              </div>
            </div>

            <div className="ld-row flip">
              <div className="ld-copy">
                <h2>Nhắc uống thuốc và tái khám qua email</h2>
                <p>
                  Đến giờ uống thuốc, bạn nhận một email ghi rõ thuốc gì, của ai. Lịch tái khám được nhắc từ hôm trước và
                  nhắc lại trong sáng hôm đó.
                </p>
              </div>
              <ol className="ld-reminders">
                <li><time>29/12, 08:00</time><span>Ngày mai Mẹ tái khám</span></li>
                <li><time>30/12, 06:30</time><span>Hôm nay Mẹ tái khám</span></li>
              </ol>
            </div>

            <div className="ld-row">
              <div className="ld-copy">
                <h2>Mỗi người trong nhà một hồ sơ</h2>
                <p>
                  Bố mẹ, con cái, ông bà đều có sổ khám, đơn thuốc và lịch sử trò chuyện riêng, nằm chung trong một tài khoản
                  của bạn.
                </p>
              </div>
              <ul className="ld-people">
                <li><span aria-hidden="true">T</span>Tôi<small>Bản thân</small></li>
                <li><span aria-hidden="true">M</span>Mẹ<small>Bố/Mẹ</small></li>
                <li><span aria-hidden="true">A</span>Bé An<small>Con</small></li>
                <li><span aria-hidden="true">N</span>Ông nội<small>Ông/Bà</small></li>
              </ul>
            </div>
          </div>
        </section>

        <section className="ld-section ld-steps" id="cach-dung">
          <div className="ld-wrap">
            <h2>Bắt đầu trong ba bước</h2>
            <ol>
              <li>
                <h3>Tạo tài khoản</h3>
                <p>Chọn tên đăng nhập và mật khẩu, thêm email nếu bạn muốn nhận nhắc lịch.</p>
              </li>
              <li>
                <h3>Lập hồ sơ</h3>
                <p>Trả lời vài câu hỏi ngắn về tuổi, chiều cao, cân nặng, bệnh nền và dị ứng.</p>
              </li>
              <li>
                <h3>Hỏi hoặc kể lần khám</h3>
                <p>Gõ chữ, hoặc bấm micro để nói. Nhập bằng giọng nói cần trình duyệt Chrome hoặc Edge.</p>
              </li>
            </ol>
          </div>
        </section>

        <section className="ld-section" id="an-toan">
          <div className="ld-wrap ld-safety">
            <div>
              <h2>Hỗ trợ bạn, không thay bác sĩ</h2>
              <p>
                Thông tin ở đây để tham khảo, không dùng để chẩn đoán hay tự kê đơn. Khi bạn mô tả dấu hiệu nguy hiểm, trợ
                lý sẽ khuyên bạn đi cấp cứu.
              </p>
              <p>Mật khẩu được mã hoá một chiều trước khi lưu, nên không ai đọc lại được.</p>
            </div>
            <a className="ld-115" href="tel:115">
              <span>Trường hợp khẩn cấp, gọi</span>
              <b>115</b>
            </a>
          </div>
        </section>
      </main>

      <footer className="ld-footer">
        <div className="ld-wrap">
          <b>Trợ lý Sức khoẻ</b>
          <span>
            <a href="#dang-nhap">Đăng nhập</a>
            <a href="#dang-ky">Đăng ký</a>
          </span>
        </div>
      </footer>
    </div>
  )
}
