       IDENTIFICATION DIVISION.
       PROGRAM-ID. INVOICE.
      *----------------------------------------------------------------
      * Invoice with returns. Each line has a signed quantity (negative
      * for returned goods). Lines of 1000.00 or more get 10 % off,
      * lines of 500.00 or more get 5 % off. Sales tax of 8.25 % is
      * added to the subtotal (ROUNDED). Reads lines until END.
      *
      * Input record (17 chars):
      *   1-6   item code
      *   7-10  quantity, S9(3) with a leading separate sign, e.g. -002
      *  11-17  unit price, 9(5)V99  e.g. 0001299 = 12.99
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-IN-REC.
           05  IN-CODE             PIC X(6).
           05  IN-QTY              PIC S9(3)
                                   SIGN IS LEADING SEPARATE CHARACTER.
           05  IN-PRICE            PIC 9(5)V99.
       01  WS-EOF                  PIC X       VALUE 'N'.
           88  END-OF-INPUT                    VALUE 'Y'.
       01  WS-LINE-AMT             PIC S9(7)V99.
       01  WS-DISC-PCT             PIC 99.
       01  WS-DISC-AMT             PIC S9(7)V99.
       01  WS-NET                  PIC S9(7)V99.
       01  WS-SUBTOTAL             PIC S9(8)V99 VALUE ZERO.
       01  WS-TAX                  PIC S9(7)V99.
       01  WS-GRAND                PIC S9(8)V99.
       01  WS-OUT-LINE.
           05  OUT-CODE            PIC X(6).
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-QTY             PIC -ZZ9.
           05  FILLER              PIC X(3)    VALUE ' X '.
           05  OUT-PRICE           PIC ZZ,ZZ9.99.
           05  FILLER              PIC X(2)    VALUE SPACES.
           05  OUT-DISC            PIC Z9.
           05  FILLER              PIC X(3)    VALUE '%  '.
           05  OUT-NET             PIC -ZZZ,ZZ9.99.
       01  WS-SUM-LINE.
           05  SUM-LABEL           PIC X(10).
           05  FILLER              PIC X(19)   VALUE SPACES.
           05  SUM-AMOUNT          PIC -Z,ZZZ,ZZ9.99.

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-LINE
           PERFORM UNTIL END-OF-INPUT
               PERFORM PRICE-LINE
               PERFORM READ-LINE
           END-PERFORM
           PERFORM PRINT-TOTALS
           STOP RUN.

       READ-LINE.
           ACCEPT WS-IN-REC
           IF IN-CODE = 'END'
               SET END-OF-INPUT TO TRUE
           END-IF.

       PRICE-LINE.
           COMPUTE WS-LINE-AMT = IN-QTY * IN-PRICE
           EVALUATE TRUE
               WHEN WS-LINE-AMT >= 1000
                   MOVE 10 TO WS-DISC-PCT
               WHEN WS-LINE-AMT >= 500
                   MOVE 5 TO WS-DISC-PCT
               WHEN OTHER
                   MOVE 0 TO WS-DISC-PCT
           END-EVALUATE
           COMPUTE WS-DISC-AMT ROUNDED =
                   WS-LINE-AMT * WS-DISC-PCT / 100
           SUBTRACT WS-DISC-AMT FROM WS-LINE-AMT GIVING WS-NET
           ADD WS-NET TO WS-SUBTOTAL
           MOVE IN-CODE     TO OUT-CODE
           MOVE IN-QTY      TO OUT-QTY
           MOVE IN-PRICE    TO OUT-PRICE
           MOVE WS-DISC-PCT TO OUT-DISC
           MOVE WS-NET      TO OUT-NET
           DISPLAY WS-OUT-LINE.

       PRINT-TOTALS.
           COMPUTE WS-TAX ROUNDED = WS-SUBTOTAL * 0.0825
           ADD WS-SUBTOTAL WS-TAX GIVING WS-GRAND
           MOVE 'SUBTOTAL'  TO SUM-LABEL
           MOVE WS-SUBTOTAL TO SUM-AMOUNT
           DISPLAY WS-SUM-LINE
           MOVE 'TAX 8.25%' TO SUM-LABEL
           MOVE WS-TAX      TO SUM-AMOUNT
           DISPLAY WS-SUM-LINE
           MOVE 'TOTAL'     TO SUM-LABEL
           MOVE WS-GRAND    TO SUM-AMOUNT
           DISPLAY WS-SUM-LINE.
