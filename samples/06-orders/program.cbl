       IDENTIFICATION DIVISION.
       PROGRAM-ID. ORDERS.
      *----------------------------------------------------------------
      * Order lines whose layouts come from copybooks: the input record
      * is copybooks/ORDER-REC.cpy, the report line copybooks/
      * RPT-LINE.cpy (COPYed in lower case, as some shops write it).
      * Each line: amount = quantity x unit price; an amount of 1000.00
      * or more is flagged BIG. Prints the count and the total. The
      * total keeps 8 integer digits, the report line shows 7, so a
      * total of 10,000,000.00 or more loses its high-order digit, as
      * COBOL drops it. Reads lines until END.
      *
      * Input record (14 chars):
      *   1-5   customer code
      *   6-8   quantity, 9(3)
      *   9-14  unit price, 9(4)V99  e.g. 001250 = 12.50
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
           COPY ORDER-REC.
       01  WS-EOF                  PIC X       VALUE 'N'.
           88  END-OF-INPUT                    VALUE 'Y'.
       01  WS-AMOUNT               PIC 9(7)V99.
       01  WS-COUNT                PIC 9(3)    VALUE ZERO.
       01  WS-TOTAL                PIC 9(8)V99 VALUE ZERO.
           COPY rpt-line.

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
           ACCEPT ORD-REC
           IF ORD-CUSTOMER = 'END'
               SET END-OF-INPUT TO TRUE
           END-IF.

       PRICE-LINE.
           COMPUTE WS-AMOUNT = ORD-QTY * ORD-PRICE
           ADD 1 TO WS-COUNT
           ADD WS-AMOUNT TO WS-TOTAL
           MOVE ORD-CUSTOMER TO RPT-CUSTOMER
           MOVE WS-AMOUNT    TO RPT-AMOUNT
           IF WS-AMOUNT >= 1000
               MOVE 'BIG' TO RPT-FLAG
           ELSE
               MOVE SPACES TO RPT-FLAG
           END-IF
           DISPLAY RPT-LINE.

       PRINT-TOTALS.
           MOVE 'COUNT'  TO RPT-CUSTOMER
           MOVE WS-COUNT TO RPT-AMOUNT
           MOVE SPACES   TO RPT-FLAG
           DISPLAY RPT-LINE
           MOVE 'TOTAL'  TO RPT-CUSTOMER
           MOVE WS-TOTAL TO RPT-AMOUNT
           DISPLAY RPT-LINE.
