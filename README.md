Clip2LaTeX - Windows 수식 변환 유틸리티

1. 개요

Clip2LaTeX는 사용자가 복사한 텍스트 또는 이미지 수식을 LaTeX 형식으로 자동 변환해주는 Windows 유틸리티 프로그램입니다.
논문 작성, 보고서 작성 시 반복되는 수식 입력 작업을 간소화하기 위해 개발되었습니다.

2. 실행 환경
OS: Windows 10 / 11
Python: 3.8 이상 (소스 실행 시)
실행파일(.exe) 사용 시 별도 설치 필요 없음

3. 설치 방법
(1) 실행파일 사용 (권장)
release/Clip2LaTeX.exe 실행
(2) Python 실행
pip install -r requirements.txt
python src/clip2latex.py

4. 실행 방법
텍스트 수식 변환
수식 텍스트 복사
프로그램 실행
"클립보드 가져오기" 클릭
"LaTeX 변환" 클릭
결과 확인 및 복사
이미지 수식 변환
수식 이미지 캡처 후 복사
"클립보드 가져오기"
"LaTeX 변환"

※ 이미지 변환은 API 키 필요

5. 관리자 권한 필요 여부
필요 없음

6. 주요 기능
클립보드 텍스트 수식 → LaTeX 변환
클립보드 이미지 수식 → LaTeX 변환
자동 결과 복사
수식 변환 이력 저장