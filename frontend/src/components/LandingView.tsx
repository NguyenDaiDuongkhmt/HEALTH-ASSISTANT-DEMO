import './landing.css'
import WhaleMark from './WhaleMark'

// Trang ngoài, hiện khi người dùng chưa đăng nhập: gói gọn trong một màn hình.
// Đăng nhập / Đăng ký là liên kết #dang-nhap / #dang-ky, App.tsx đọc hash để mở màn hình tương ứng.
export default function LandingView() {
  return (
    <div className="landing">
      <svg className="ld-sea" viewBox="0 0 1440 900" preserveAspectRatio="none" aria-hidden="true">
        <path fill="#0f5c9e" d="M0 250C240 190 420 300 720 250C1020 200 1200 300 1440 240V900H0Z" />
        <path fill="#0b4a85" d="M0 640C260 580 480 700 760 640C1040 580 1220 690 1440 620V900H0Z" />
      </svg>

      <header className="ld-header">
        <span className="ld-brand">
          <WhaleMark />
          OCEAN
        </span>
        <div className="ld-account">
          <a className="ld-btn quiet" href="#dang-nhap">Đăng nhập</a>
          <a className="ld-btn solid" href="#dang-ky">Đăng ký</a>
        </div>
      </header>

      <main className="ld-main">
        <div className="ld-text">
          <h1>Chăm sức khoẻ cho cả nhà</h1>
          <p>Hỏi đáp về sức khoẻ, ghi sổ khám bệnh, nhắc giờ uống thuốc và ngày tái khám.</p>
          <a className="ld-btn solid big" href="#dang-ky">Bắt đầu</a>
        </div>

        <svg className="ld-whale" viewBox="20 0 820 460" aria-hidden="true">
          <g className="ld-spout" fill="none" stroke="#cfe6f5" strokeWidth="12" strokeLinecap="round">
            <path d="M246 78C246 44 226 24 196 26" />
            <path d="M246 78C246 44 266 24 296 26" />
          </g>
          <path fill="#08294f" d="M40 262C36 160 160 96 318 98C470 100 566 158 628 204C662 228 690 214 698 176C672 168 636 146 618 104C664 98 704 112 726 146C740 108 776 84 822 84C818 132 790 168 752 184C748 268 668 338 540 368C390 402 200 394 108 350C62 328 42 300 40 262Z" />
          <path fill="#d9ecf8" d="M40 268C120 304 236 310 340 294C430 280 508 306 566 361C410 402 200 394 108 350C64 329 44 302 40 268Z" />
          <g fill="none" stroke="#97c1dd" strokeWidth="5" strokeLinecap="round">
            <path d="M84 312C160 336 250 340 330 330" />
            <path d="M118 338C190 358 280 362 372 350" />
            <path d="M180 364C250 376 330 377 410 368" />
          </g>
          <path fill="#051c38" d="M300 304C312 372 366 428 436 440C446 384 424 326 380 296C356 284 316 286 300 304Z" />
          <circle cx="186" cy="246" r="11" fill="#fff" />
          <circle cx="183" cy="247" r="6" fill="#051c38" />
        </svg>
      </main>

      <p className="ld-note">Thông tin để tham khảo, không thay bác sĩ. Khẩn cấp gọi <a href="tel:115">115</a>.</p>
    </div>
  )
}
