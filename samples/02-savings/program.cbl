       IDENTIFICATION DIVISION.
       PROGRAM-ID. SAVINGS.
      *----------------------------------------------------------------
      * Savings account projection. For each account: every year the
      * interest is added (ROUNDED) and an account fee of 0.15 % of
      * the balance is taken off (truncated, no ROUNDED). Reads one
      * account per line until a line that holds only END.
      *
      * Input record (15 chars):
      *   1-9   opening balance, 9(7)V99  e.g. 001000000 = 10000.00
      *  10-13  annual rate in %, 99V99   e.g. 0350      = 3.50
      *  14-15  years, 99
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-IN-REC.
           05  IN-BALANCE          PIC 9(7)V99.
           05  IN-RATE             PIC 99V99.
           05  IN-YEARS            PIC 99.
       01  WS-EOF                  PIC X       VALUE 'N'.
       01  WS-ACCOUNT              PIC 99      VALUE ZERO.
       01  WS-YEAR                 PIC 99.
       01  WS-BALANCE              PIC 9(7)V99.
       01  WS-INTEREST             PIC 9(6)V99.
       01  WS-FEE                  PIC 9(5)V99.
       01  WS-HEADER.
           05  FILLER              PIC X(8)    VALUE 'ACCOUNT '.
           05  HDR-ACCOUNT         PIC 99.
           05  FILLER              PIC X(10)   VALUE '  OPENING '.
           05  HDR-BALANCE         PIC Z,ZZZ,ZZ9.99.
           05  FILLER              PIC X(7)    VALUE '  RATE '.
           05  HDR-RATE            PIC Z9.99.
           05  FILLER              PIC X       VALUE '%'.
       01  WS-YEAR-LINE.
           05  FILLER              PIC X(7)    VALUE '  YEAR '.
           05  OUT-YEAR            PIC 99.
           05  FILLER              PIC X(11)   VALUE '  INTEREST '.
           05  OUT-INTEREST        PIC ZZZ,ZZ9.99.
           05  FILLER              PIC X(6)    VALUE '  FEE '.
           05  OUT-FEE             PIC ZZ,ZZ9.99.
           05  FILLER              PIC X(10)   VALUE '  BALANCE '.
           05  OUT-BALANCE         PIC Z,ZZZ,ZZ9.99.

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-ACCOUNT
           PERFORM UNTIL WS-EOF = 'Y'
               PERFORM PROJECT-ACCOUNT
               PERFORM READ-ACCOUNT
           END-PERFORM
           STOP RUN.

       READ-ACCOUNT.
           ACCEPT WS-IN-REC
           IF WS-IN-REC = 'END'
               MOVE 'Y' TO WS-EOF
           END-IF.

       PROJECT-ACCOUNT.
           ADD 1 TO WS-ACCOUNT
           MOVE IN-BALANCE TO WS-BALANCE
           MOVE WS-ACCOUNT TO HDR-ACCOUNT
           MOVE IN-BALANCE TO HDR-BALANCE
           MOVE IN-RATE    TO HDR-RATE
           DISPLAY WS-HEADER
           PERFORM VARYING WS-YEAR FROM 1 BY 1
                   UNTIL WS-YEAR > IN-YEARS
               COMPUTE WS-INTEREST ROUNDED =
                       WS-BALANCE * IN-RATE / 100
               COMPUTE WS-FEE = WS-BALANCE * 0.0015
               COMPUTE WS-BALANCE =
                       WS-BALANCE + WS-INTEREST - WS-FEE
               MOVE WS-YEAR     TO OUT-YEAR
               MOVE WS-INTEREST TO OUT-INTEREST
               MOVE WS-FEE      TO OUT-FEE
               MOVE WS-BALANCE  TO OUT-BALANCE
               DISPLAY WS-YEAR-LINE
           END-PERFORM.
