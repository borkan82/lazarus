       IDENTIFICATION DIVISION.
       PROGRAM-ID. FXCONV.
      *----------------------------------------------------------------
      * Converts payments (positive) and refunds (negative) to USD at a
      * fixed rate per currency, ROUNDED to the cent. Payments pay a
      * fee of 1.5 % of the USD amount (ROUNDED); refunds pay none. A
      * currency without a rate is reported and skipped. Ends with the
      * totals, the average USD amount per converted line (ROUNDED) and
      * the line counts. Reads lines until END.
      *
      * Input record (12 chars):
      *   1-3   currency code
      *   4-12  amount, S9(6)V99 with a leading separate sign,
      *         e.g. -00001050 = -10.50
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-IN-REC.
           05  IN-CCY              PIC X(3).
           05  IN-AMOUNT           PIC S9(6)V99
                                   SIGN IS LEADING SEPARATE CHARACTER.
       01  WS-EOF                  PIC X       VALUE 'N'.
           88  END-OF-INPUT                    VALUE 'Y'.
       01  WS-RATE                 PIC 9(3)V9(4).
       01  WS-USD                  PIC S9(7)V99.
       01  WS-FEE                  PIC S9(5)V99.
       01  WS-COUNT                PIC 9(3)    VALUE ZERO.
       01  WS-REJECTED             PIC 9(3)    VALUE ZERO.
       01  WS-TOTAL-USD            PIC S9(7)V99 VALUE ZERO.
       01  WS-TOTAL-FEES           PIC S9(5)V99 VALUE ZERO.
       01  WS-AVERAGE              PIC S9(7)V99 VALUE ZERO.
       01  WS-OUT-LINE.
           05  OUT-CCY             PIC X(3).
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-AMOUNT          PIC -ZZZ,ZZ9.99.
           05  FILLER              PIC X(3)    VALUE ' @ '.
           05  OUT-RATE            PIC ZZ9.9999.
           05  FILLER              PIC X(3)    VALUE ' = '.
           05  OUT-USD             PIC -Z,ZZZ,ZZ9.99.
           05  FILLER              PIC X(6)    VALUE '  FEE '.
           05  OUT-FEE             PIC -ZZ,ZZ9.99.
       01  WS-REJECT-LINE.
           05  FILLER              PIC X(13)   VALUE 'NO RATE FOR: '.
           05  REJ-CCY             PIC X(3).
       01  WS-SUM-LINE.
           05  SUM-LABEL           PIC X(12).
           05  SUM-AMOUNT          PIC -Z,ZZZ,ZZ9.99.

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-PAYMENT
           PERFORM UNTIL END-OF-INPUT
               PERFORM CONVERT-PAYMENT
               PERFORM READ-PAYMENT
           END-PERFORM
           PERFORM PRINT-SUMMARY
           STOP RUN.

       READ-PAYMENT.
           ACCEPT WS-IN-REC
           IF IN-CCY = 'END'
               SET END-OF-INPUT TO TRUE
           END-IF.

       CONVERT-PAYMENT.
           EVALUATE IN-CCY
               WHEN 'EUR'
                   MOVE 1.0850 TO WS-RATE
               WHEN 'GBP'
                   MOVE 1.2700 TO WS-RATE
               WHEN 'CHF'
                   MOVE 1.1250 TO WS-RATE
               WHEN 'JPY'
                   MOVE 0.0067 TO WS-RATE
               WHEN OTHER
                   MOVE ZERO TO WS-RATE
           END-EVALUATE
           IF WS-RATE = ZERO
               ADD 1 TO WS-REJECTED
               MOVE IN-CCY TO REJ-CCY
               DISPLAY WS-REJECT-LINE
           ELSE
               COMPUTE WS-USD ROUNDED = IN-AMOUNT * WS-RATE
               IF WS-USD > 0
                   COMPUTE WS-FEE ROUNDED = WS-USD * 0.015
               ELSE
                   MOVE ZERO TO WS-FEE
               END-IF
               ADD 1 TO WS-COUNT
               ADD WS-USD TO WS-TOTAL-USD
               ADD WS-FEE TO WS-TOTAL-FEES
               MOVE IN-CCY    TO OUT-CCY
               MOVE IN-AMOUNT TO OUT-AMOUNT
               MOVE WS-RATE   TO OUT-RATE
               MOVE WS-USD    TO OUT-USD
               MOVE WS-FEE    TO OUT-FEE
               DISPLAY WS-OUT-LINE
           END-IF.

       PRINT-SUMMARY.
           IF WS-COUNT > 0
               DIVIDE WS-TOTAL-USD BY WS-COUNT
                   GIVING WS-AVERAGE ROUNDED
           END-IF
           MOVE 'CONVERTED'   TO SUM-LABEL
           MOVE WS-TOTAL-USD  TO SUM-AMOUNT
           DISPLAY WS-SUM-LINE
           MOVE 'FEES'        TO SUM-LABEL
           MOVE WS-TOTAL-FEES TO SUM-AMOUNT
           DISPLAY WS-SUM-LINE
           MOVE 'AVERAGE'     TO SUM-LABEL
           MOVE WS-AVERAGE    TO SUM-AMOUNT
           DISPLAY WS-SUM-LINE
           DISPLAY 'LINES: ' WS-COUNT ' REJECTED: ' WS-REJECTED.
