      * One report line (23 chars).
       01  RPT-LINE.
           05  RPT-CUSTOMER        PIC X(5).
           05  FILLER              PIC X(2)    VALUE SPACES.
           05  RPT-AMOUNT          PIC Z,ZZZ,ZZ9.99.
           05  FILLER              PIC X       VALUE SPACE.
           05  RPT-FLAG            PIC X(3).
